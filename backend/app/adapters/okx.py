import asyncio
import logging
import time

import orjson
import websockets

from app.adapters.base import ExchangeAdapter, OnOrderBook, OnTick, run_with_backoff, scale_levels
from app.fees import FeeSchedule
from app.models.orderbook import OrderBook
from app.models.tick import MarketType, Tick
from app.symbols.discovery import MarketMeta

logger = logging.getLogger(__name__)

WS_URL = "wss://ws.okx.com:8443/ws/v5/public"
# OKX caps a single subscribe message at 64KB total arg length; keep chunks
# well under that. No documented cap on total subscriptions per connection.
SUBSCRIBE_CHUNK_SIZE = 200
SUBSCRIBE_INTERVAL_SECONDS = 0.2
PING_INTERVAL_SECONDS = 20


def _parse_levels(raw: list) -> list[tuple[float, float]]:
    # Each level is [price, size, deprecated "0", numOrders, ...]; keep price/size only.
    return [(float(level[0]), float(level[1])) for level in raw]


def _to_float(v) -> float | None:
    return float(v) if v not in (None, "") else None


def _parse_ticker(inst_id: str, norm_symbol: str, market_type: MarketType, data: dict) -> Tick | None:
    last = _to_float(data.get("last"))
    if last is None:
        return None
    vol_ccy_24h = _to_float(data.get("volCcy24h"))
    # For SPOT, volCcy24h is already quote-currency turnover. For SWAP/FUTURES
    # it's denominated in the underlying (base) coin -- approximate quote
    # volume by multiplying by last price, matching the quote-volume
    # convention the other adapters use.
    volume_24h = vol_ccy_24h if market_type == MarketType.SPOT or vol_ccy_24h is None else vol_ccy_24h * last
    return Tick(
        exchange="okx",
        raw_symbol=inst_id,
        norm_symbol=norm_symbol,
        market_type=market_type,
        last_price=last,
        bid_price=_to_float(data.get("bidPx")),
        ask_price=_to_float(data.get("askPx")),
        volume_24h=volume_24h,
        ts_exchange=_to_float(data.get("ts")),
    )


def _parse_mark_price(inst_id: str, norm_symbol: str, data: dict) -> Tick | None:
    mark = _to_float(data.get("markPx"))
    if mark is None:
        return None
    return Tick(
        exchange="okx",
        raw_symbol=inst_id,
        norm_symbol=norm_symbol,
        market_type=MarketType.PERP,
        mark_price=mark,
        ts_exchange=_to_float(data.get("ts")),
    )


def _parse_funding_rate(inst_id: str, norm_symbol: str, data: dict) -> Tick | None:
    rate = _to_float(data.get("fundingRate"))
    if rate is None:
        return None
    return Tick(
        exchange="okx",
        raw_symbol=inst_id,
        norm_symbol=norm_symbol,
        market_type=MarketType.PERP,
        funding_rate=rate,
        next_funding_time=_to_float(data.get("nextFundingTime")),
        ts_exchange=_to_float(data.get("ts")),
    )


class OKXAdapter(ExchangeAdapter):
    name = "okx"
    # Regular-tier (Lv1) taker rates: 0.10% spot, 0.05% USDT-margined swap.
    fees = FeeSchedule(spot_taker_pct=0.10, perp_taker_pct=0.05)

    async def _run_once(self, markets: list[MarketMeta], on_tick: OnTick) -> None:
        raw_to_norm = self.raw_to_norm(markets)
        market_type_by_id = {m.raw_symbol: m.market_type for m in markets}
        perp = self.by_market_type(markets, MarketType.PERP)

        args: list[dict] = [{"channel": "tickers", "instId": m.raw_symbol} for m in markets]
        args += [{"channel": "mark-price", "instId": m.raw_symbol} for m in perp]
        args += [{"channel": "funding-rate", "instId": m.raw_symbol} for m in perp]

        async with websockets.connect(WS_URL, ping_interval=None) as ws:
            await self._subscribe(ws, args)
            self.connected = True
            self._reset_backoff()
            ping_task = asyncio.create_task(self._ping_loop(ws))
            try:
                async for message in ws:
                    self.last_message_at = time.time()
                    if message == "pong":
                        continue
                    msg = orjson.loads(message)
                    arg = msg.get("arg")
                    data = msg.get("data")
                    if not arg or not data:
                        continue
                    channel = arg.get("channel")
                    inst_id = arg.get("instId")
                    norm = raw_to_norm.get(inst_id)
                    if norm is None:
                        continue
                    for entry in data:
                        tick = self._parse(channel, inst_id, norm, market_type_by_id, entry)
                        if tick:
                            on_tick(tick)
            finally:
                ping_task.cancel()

    @staticmethod
    def _parse(channel: str, inst_id: str, norm: str, market_type_by_id: dict, entry: dict) -> Tick | None:
        if channel == "tickers":
            return _parse_ticker(inst_id, norm, market_type_by_id[inst_id], entry)
        if channel == "mark-price":
            return _parse_mark_price(inst_id, norm, entry)
        if channel == "funding-rate":
            return _parse_funding_rate(inst_id, norm, entry)
        return None

    @staticmethod
    async def _ping_loop(ws) -> None:
        try:
            while True:
                await asyncio.sleep(PING_INTERVAL_SECONDS)
                await ws.send("ping")
        except asyncio.CancelledError:
            pass

    @staticmethod
    async def _subscribe(ws, args: list[dict]) -> None:
        for i in range(0, len(args), SUBSCRIBE_CHUNK_SIZE):
            chunk = args[i : i + SUBSCRIBE_CHUNK_SIZE]
            await ws.send(orjson.dumps({"op": "subscribe", "args": chunk}).decode())
            await asyncio.sleep(SUBSCRIBE_INTERVAL_SECONDS)

    async def watch_orderbook(self, market: MarketMeta, on_book: OnOrderBook) -> None:
        arg = {"channel": "books5", "instId": market.raw_symbol}

        async def _connection_once() -> None:
            async with websockets.connect(WS_URL, ping_interval=None) as ws:
                await ws.send(orjson.dumps({"op": "subscribe", "args": [arg]}).decode())
                ping_task = asyncio.create_task(self._ping_loop(ws))
                try:
                    async for message in ws:
                        if message == "pong":
                            continue
                        msg = orjson.loads(message)
                        data = msg.get("data")
                        if not data:
                            continue
                        for entry in data:
                            on_book(
                                OrderBook(
                                    exchange=self.name,
                                    norm_symbol=market.norm_symbol,
                                    market_type=market.market_type,
                                    bids=scale_levels(_parse_levels(entry.get("bids") or []), market.contract_size),
                                    asks=scale_levels(_parse_levels(entry.get("asks") or []), market.contract_size),
                                )
                            )
                finally:
                    ping_task.cancel()

        await run_with_backoff(f"{self.name} orderbook {market.norm_symbol}", _connection_once)
