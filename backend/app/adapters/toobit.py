import asyncio
import logging
import time

import httpx
import orjson
import websockets

from app.adapters.base import ExchangeAdapter, OnOrderBook, OnTick, run_with_backoff, scale_levels
from app.fees import FeeSchedule
from app.models.orderbook import OrderBook
from app.models.tick import MarketType, Tick
from app.symbols.discovery import MarketMeta

logger = logging.getLogger(__name__)

# One gateway serves both spot ("BTCUSDT") and swap ("BTC-SWAP-USDT") symbols.
WS_URL = "wss://stream.toobit.com/quote/ws/v1"
SUBSCRIBE_CHUNK_SIZE = 50
SUBSCRIBE_INTERVAL_SECONDS = 0.2
PING_INTERVAL_SECONDS = 20
# Toobit has no public funding-rate WS stream (confirmed against its futures
# market-data docs: trade/kline/realtimes/depth/diffDepth/bookTicker/markPrice
# only) -- but the rate is available as a single bulk, unauthenticated REST
# call covering every symbol, so poll that instead of leaving it blank.
FUNDING_REST_URL = "https://api.toobit.com/api/v1/futures/fundingRate"
FUNDING_POLL_INTERVAL_SECONDS = 60.0
FUNDING_REQUEST_TIMEOUT_SECONDS = 10.0


def _to_float(v) -> float | None:
    return float(v) if v not in (None, "") else None


def _parse_levels(raw: list) -> list[tuple[float, float]]:
    return [(float(p), float(q)) for p, q in raw]


def _parse_realtime(symbol: str, norm_symbol: str, market_type: MarketType, entry: dict) -> Tick | None:
    last = _to_float(entry.get("c"))
    if last is None:
        return None
    return Tick(
        exchange="toobit",
        raw_symbol=symbol,
        norm_symbol=norm_symbol,
        market_type=market_type,
        last_price=last,
        volume_24h=_to_float(entry.get("qv")),
        ts_exchange=_to_float(entry.get("t")),
    )


def _parse_spot_depth(symbol: str, norm_symbol: str, entry: dict) -> Tick | None:
    bids = entry.get("b") or []
    asks = entry.get("a") or []
    if not bids or not asks:
        return None
    return Tick(
        exchange="toobit",
        raw_symbol=symbol,
        norm_symbol=norm_symbol,
        market_type=MarketType.SPOT,
        bid_price=_to_float(bids[0][0]),
        ask_price=_to_float(asks[0][0]),
        ts_exchange=_to_float(entry.get("t")),
    )


def _parse_book_ticker(symbol: str, norm_symbol: str, data: dict) -> Tick | None:
    bid = _to_float(data.get("b"))
    ask = _to_float(data.get("a"))
    if bid is None and ask is None:
        return None
    return Tick(
        exchange="toobit",
        raw_symbol=symbol,
        norm_symbol=norm_symbol,
        market_type=MarketType.PERP,
        bid_price=bid,
        ask_price=ask,
        ts_exchange=_to_float(data.get("t")),
    )


def _parse_mark_price(symbol: str, norm_symbol: str, data: dict) -> Tick | None:
    mark = _to_float(data.get("price"))
    if mark is None:
        return None
    return Tick(
        exchange="toobit",
        raw_symbol=symbol,
        norm_symbol=norm_symbol,
        market_type=MarketType.PERP,
        mark_price=mark,
        ts_exchange=_to_float(data.get("time")),
    )


class ToobitAdapter(ExchangeAdapter):
    name = "toobit"
    # Standard-tier taker rates: 0.10% spot, 0.06% USDT-margined swap.
    fees = FeeSchedule(spot_taker_pct=0.10, perp_taker_pct=0.06)

    async def _run_once(self, markets: list[MarketMeta], on_tick: OnTick) -> None:
        perp = self.by_market_type(markets, MarketType.PERP)
        tasks = [asyncio.create_task(self._stream(markets, on_tick))]
        if perp:
            tasks.append(asyncio.create_task(self._poll_funding(perp, on_tick)))
        await asyncio.gather(*tasks)

    async def _stream(self, markets: list[MarketMeta], on_tick: OnTick) -> None:
        raw_to_norm = self.raw_to_norm(markets)
        market_type_by_id = {m.raw_symbol: m.market_type for m in markets}
        spot = self.by_market_type(markets, MarketType.SPOT)
        perp = self.by_market_type(markets, MarketType.PERP)

        args: list[dict] = [self._sub_request("realtimes", markets)]
        if spot:
            args.append(self._sub_request("depth", spot))
        if perp:
            args.append(self._sub_request("bookTicker", perp))
            args.append(self._sub_request("markPrice", perp))

        async with websockets.connect(WS_URL, ping_interval=None) as ws:
            await self._subscribe(ws, args)
            self.connected = True
            self._reset_backoff()
            ping_task = asyncio.create_task(self._ping_loop(ws))
            try:
                async for message in ws:
                    self.last_message_at = time.time()
                    msg = orjson.loads(message)
                    if "pong" in msg:
                        continue
                    topic = msg.get("topic")
                    data = msg.get("data")
                    if not topic or not data:
                        continue
                    for tick in self._parse(topic, data, raw_to_norm, market_type_by_id):
                        if tick:
                            on_tick(tick)
            finally:
                ping_task.cancel()

    async def _poll_funding(self, perp: list[MarketMeta], on_tick: OnTick) -> None:
        raw_to_norm = self.raw_to_norm(perp)
        async with httpx.AsyncClient(timeout=FUNDING_REQUEST_TIMEOUT_SECONDS) as client:
            while True:
                try:
                    resp = await client.get(FUNDING_REST_URL)
                    resp.raise_for_status()
                    for entry in resp.json():
                        symbol = entry.get("symbol")
                        norm = raw_to_norm.get(symbol)
                        if norm is None:
                            continue
                        rate = _to_float(entry.get("rate"))
                        if rate is None:
                            continue
                        on_tick(
                            Tick(
                                exchange="toobit",
                                raw_symbol=symbol,
                                norm_symbol=norm,
                                market_type=MarketType.PERP,
                                funding_rate=rate,
                                next_funding_time=_to_float(entry.get("nextFundingTime")),
                            )
                        )
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("%s: funding rate poll failed", self.name)
                await asyncio.sleep(FUNDING_POLL_INTERVAL_SECONDS)

    @staticmethod
    def _parse(topic: str, data, raw_to_norm: dict[str, str], market_type_by_id: dict) -> list[Tick | None]:
        if topic == "realtimes":
            out = []
            for entry in data:
                symbol = entry.get("s")
                norm = raw_to_norm.get(symbol)
                if norm is None:
                    continue
                out.append(_parse_realtime(symbol, norm, market_type_by_id[symbol], entry))
            return out
        if topic == "depth":
            out = []
            for entry in data:
                symbol = entry.get("s")
                norm = raw_to_norm.get(symbol)
                if norm is None:
                    continue
                out.append(_parse_spot_depth(symbol, norm, entry))
            return out
        if topic == "bookTicker":
            symbol = data.get("s")
            norm = raw_to_norm.get(symbol)
            return [_parse_book_ticker(symbol, norm, data)] if norm else []
        if topic == "markPrice":
            # Unlike the docs' batched example, live pushes send one symbol's
            # mark price per message, as a single object keyed "symbolId"/"price"
            # (not a list of "symbol"/"markPrice" entries).
            symbol = data.get("symbolId")
            norm = raw_to_norm.get(symbol)
            return [_parse_mark_price(symbol, norm, data)] if norm else []
        return []

    @staticmethod
    def _sub_request(topic: str, markets: list[MarketMeta]) -> dict:
        return {"symbol": ",".join(m.raw_symbol for m in markets), "topic": topic, "event": "sub"}

    @staticmethod
    async def _ping_loop(ws) -> None:
        try:
            while True:
                await asyncio.sleep(PING_INTERVAL_SECONDS)
                await ws.send(orjson.dumps({"ping": int(time.time() * 1000)}).decode())
        except asyncio.CancelledError:
            pass

    @staticmethod
    async def _subscribe(ws, requests: list[dict]) -> None:
        for request in requests:
            symbols = request["symbol"].split(",")
            for i in range(0, len(symbols), SUBSCRIBE_CHUNK_SIZE):
                chunk = symbols[i : i + SUBSCRIBE_CHUNK_SIZE]
                await ws.send(orjson.dumps({**request, "symbol": ",".join(chunk)}).decode())
                await asyncio.sleep(SUBSCRIBE_INTERVAL_SECONDS)

    async def watch_orderbook(self, market: MarketMeta, on_book: OnOrderBook) -> None:
        # Same "depth" topic the spot stream already uses for top-of-book bid/
        # ask -- its entries carry full multi-level "b"/"a" arrays, only the
        # top level was used before. Toobit's futures docs list "depth" as a
        # available topic too, so reuse it for perp rather than bookTicker's
        # single top level.
        request = {"symbol": market.raw_symbol, "topic": "depth", "event": "sub"}

        async def _connection_once() -> None:
            async with websockets.connect(WS_URL, ping_interval=None) as ws:
                await ws.send(orjson.dumps(request).decode())
                ping_task = asyncio.create_task(self._ping_loop(ws))
                try:
                    async for message in ws:
                        msg = orjson.loads(message)
                        if "pong" in msg:
                            continue
                        if msg.get("topic") != "depth":
                            continue
                        data = msg.get("data")
                        if not data:
                            continue
                        entries = data if isinstance(data, list) else [data]
                        for entry in entries:
                            if entry.get("s") != market.raw_symbol:
                                continue
                            bids = entry.get("b") or []
                            asks = entry.get("a") or []
                            if not bids and not asks:
                                continue
                            on_book(
                                OrderBook(
                                    exchange=self.name,
                                    norm_symbol=market.norm_symbol,
                                    market_type=market.market_type,
                                    bids=scale_levels(_parse_levels(bids), market.contract_size),
                                    asks=scale_levels(_parse_levels(asks), market.contract_size),
                                )
                            )
                finally:
                    ping_task.cancel()

        await run_with_backoff(f"{self.name} orderbook {market.norm_symbol}", _connection_once)
