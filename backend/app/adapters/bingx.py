import asyncio
import gzip
import logging
import time
import uuid as uuid_lib

import httpx
import orjson
import websockets

from app.adapters.base import ExchangeAdapter, OnOrderBook, OnTick, run_with_backoff, scale_levels
from app.fees import FeeSchedule
from app.models.orderbook import OrderBook
from app.models.tick import MarketType, Tick
from app.symbols.discovery import MarketMeta

logger = logging.getLogger(__name__)

SPOT_WS_URL = "wss://open-api-ws.bingx.com/market"
SWAP_WS_URL = "wss://open-api-swap.bingx.com/swap-market"
# BingX caps a connection at 200 subscriptions (raised from 50 on 2024-08-20);
# leave headroom below that per connection.
MAX_SUBSCRIPTIONS_PER_CONNECTION = 180
SUBSCRIBE_INTERVAL_SECONDS = 0.05
CONNECTION_STAGGER_SECONDS = 0.3
# BingX has no public WS channel for perp mark price / funding rate (ccxt's
# bingx.pro adapter implements watchTicker/watchTrades/watchOrderBook but no
# watchFundingRate either) -- but the data does exist over REST as a single
# bulk, unauthenticated call covering every symbol, so poll it instead of
# leaving perp ticks without mark_price/funding_rate.
FUNDING_REST_URL = "https://open-api.bingx.com/openApi/swap/v2/quote/premiumIndex"
FUNDING_POLL_INTERVAL_SECONDS = 60.0
FUNDING_REQUEST_TIMEOUT_SECONDS = 10.0


def _chunk(items: list, size: int) -> list[list]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def _to_float(v) -> float | None:
    return float(v) if v not in (None, "") else None


def _parse_levels(raw: list) -> list[tuple[float, float]]:
    return [(float(p), float(q)) for p, q in raw]


def _parse_ticker(symbol: str, norm_symbol: str, market_type: MarketType, data: dict) -> Tick | None:
    last = _to_float(data.get("c"))
    if last is None:
        return None
    return Tick(
        exchange="bingx",
        raw_symbol=symbol,
        norm_symbol=norm_symbol,
        market_type=market_type,
        last_price=last,
        bid_price=_to_float(data.get("B")),
        ask_price=_to_float(data.get("A")),
        # "q" is quote-currency volume, "v" base-asset volume.
        volume_24h=_to_float(data.get("q")),
        ts_exchange=_to_float(data.get("C") or data.get("E")),
    )


def _parse_funding_entry(symbol: str, norm_symbol: str, entry: dict) -> Tick | None:
    rate = _to_float(entry.get("lastFundingRate"))
    mark = _to_float(entry.get("markPrice"))
    if rate is None and mark is None:
        return None
    return Tick(
        exchange="bingx",
        raw_symbol=symbol,
        norm_symbol=norm_symbol,
        market_type=MarketType.PERP,
        mark_price=mark,
        funding_rate=rate,
        next_funding_time=_to_float(entry.get("nextFundingTime")),
    )


class BingXAdapter(ExchangeAdapter):
    name = "bingx"
    # Standard (VIP0) taker rates: 0.10% spot, 0.05% USDT-M perpetual.
    fees = FeeSchedule(spot_taker_pct=0.10, perp_taker_pct=0.05)

    def __init__(self) -> None:
        super().__init__()
        self._connection_count = 0
        self._connected_count = 0

    def _mark_connected(self, delta: int) -> None:
        self._connected_count += delta
        self.connected = 0 < self._connection_count == self._connected_count

    async def _run_once(self, markets: list[MarketMeta], on_tick: OnTick) -> None:
        spot_groups = _chunk(self.by_market_type(markets, MarketType.SPOT), MAX_SUBSCRIPTIONS_PER_CONNECTION)
        perp_groups = _chunk(self.by_market_type(markets, MarketType.PERP), MAX_SUBSCRIPTIONS_PER_CONNECTION)

        self._connection_count = len(spot_groups) + len(perp_groups)
        self._connected_count = 0

        tasks = [
            asyncio.create_task(
                self._stream(SPOT_WS_URL, g, MarketType.SPOT, on_tick, i * CONNECTION_STAGGER_SECONDS)
            )
            for i, g in enumerate(spot_groups)
        ]
        tasks += [
            asyncio.create_task(
                self._stream(SWAP_WS_URL, g, MarketType.PERP, on_tick, i * CONNECTION_STAGGER_SECONDS)
            )
            for i, g in enumerate(perp_groups)
        ]
        perp = self.by_market_type(markets, MarketType.PERP)
        if perp:
            tasks.append(asyncio.create_task(self._poll_funding(perp, on_tick)))
        if not tasks:
            return
        await asyncio.gather(*tasks)

    async def _poll_funding(self, perp: list[MarketMeta], on_tick: OnTick) -> None:
        raw_to_norm = self.raw_to_norm(perp)
        async with httpx.AsyncClient(timeout=FUNDING_REQUEST_TIMEOUT_SECONDS) as client:
            while True:
                try:
                    resp = await client.get(FUNDING_REST_URL)
                    resp.raise_for_status()
                    for entry in resp.json().get("data", []):
                        symbol = entry.get("symbol")
                        norm = raw_to_norm.get(symbol)
                        if norm is None:
                            continue
                        tick = _parse_funding_entry(symbol, norm, entry)
                        if tick:
                            on_tick(tick)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("%s: funding rate poll failed", self.name)
                await asyncio.sleep(FUNDING_POLL_INTERVAL_SECONDS)

    async def _stream(
        self,
        url: str,
        markets: list[MarketMeta],
        market_type: MarketType,
        on_tick: OnTick,
        start_delay: float = 0.0,
    ) -> None:
        if start_delay:
            await asyncio.sleep(start_delay)
        raw_to_norm = self.raw_to_norm(markets)
        is_swap = market_type == MarketType.PERP
        async with websockets.connect(url, ping_interval=None) as ws:
            await self._subscribe(ws, [m.raw_symbol for m in markets], is_swap)
            self._mark_connected(1)
            self._reset_backoff()
            try:
                async for raw_message in ws:
                    self.last_message_at = time.time()
                    text = gzip.decompress(raw_message).decode()
                    if text == "Ping":
                        await ws.send("Pong")
                        continue
                    msg = orjson.loads(text)
                    if "ping" in msg:
                        await ws.send(orjson.dumps({"pong": msg.get("ping"), "time": msg.get("time")}).decode())
                        continue
                    data_type = msg.get("dataType", "")
                    if "@ticker" not in data_type:
                        continue
                    data = msg.get("data")
                    if not data:
                        continue
                    symbol = data_type.split("@")[0]
                    norm = raw_to_norm.get(symbol)
                    if norm is None:
                        continue
                    tick = _parse_ticker(symbol, norm, market_type, data)
                    if tick:
                        on_tick(tick)
            finally:
                self._mark_connected(-1)

    @staticmethod
    async def _subscribe(ws, symbols: list[str], is_swap: bool) -> None:
        for symbol in symbols:
            request: dict = {"id": str(uuid_lib.uuid4()), "dataType": f"{symbol}@ticker"}
            if is_swap:
                request["reqType"] = "sub"
            await ws.send(orjson.dumps(request).decode())
            await asyncio.sleep(SUBSCRIBE_INTERVAL_SECONDS)

    async def watch_orderbook(self, market: MarketMeta, on_book: OnOrderBook) -> None:
        url = SPOT_WS_URL if market.market_type == MarketType.SPOT else SWAP_WS_URL
        is_swap = market.market_type == MarketType.PERP
        data_type = f"{market.raw_symbol}@depth20"

        async def _connection_once() -> None:
            async with websockets.connect(url, ping_interval=None) as ws:
                request: dict = {"id": str(uuid_lib.uuid4()), "dataType": data_type}
                if is_swap:
                    request["reqType"] = "sub"
                await ws.send(orjson.dumps(request).decode())
                async for raw_message in ws:
                    text = gzip.decompress(raw_message).decode()
                    if text == "Ping":
                        await ws.send("Pong")
                        continue
                    msg = orjson.loads(text)
                    if "ping" in msg:
                        await ws.send(orjson.dumps({"pong": msg.get("ping"), "time": msg.get("time")}).decode())
                        continue
                    if msg.get("dataType") != data_type:
                        continue
                    data = msg.get("data")
                    if not data:
                        continue
                    on_book(
                        OrderBook(
                            exchange=self.name,
                            norm_symbol=market.norm_symbol,
                            market_type=market.market_type,
                            bids=scale_levels(_parse_levels(data.get("bids") or []), market.contract_size),
                            asks=scale_levels(_parse_levels(data.get("asks") or []), market.contract_size),
                        )
                    )

        await run_with_backoff(f"{self.name} orderbook {market.norm_symbol}", _connection_once)
