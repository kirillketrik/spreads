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

SPOT_WS_URL = "wss://stream.binance.com:9443/ws"
# Binance's 2026-04-23 futures WS routing migration split streams across
# /public, /market, /private roots; unrouted connections (the old bare /ws
# endpoint) now silently only carry /public data. @ticker and @markPrice
# are both /market streams, so we must connect through that route.
FUTURES_WS_URL = "wss://fstream.binance.com/market/ws"
# Depth streams (@depth*) are NOT /market streams despite living alongside
# @ticker/@markPrice in the docs -- confirmed live: subscribing on /market/ws
# gets a clean subscribe ack but zero depth pushes ever arrive. They route
# through /public/ws instead.
FUTURES_DEPTH_WS_URL = "wss://fstream.binance.com/public/ws"
SUBSCRIBE_CHUNK_SIZE = 20
SUBSCRIBE_INTERVAL_SECONDS = 0.35  # stay safely under Binance's 5 incoming msgs/sec limit
MAX_STREAMS_PER_CONNECTION = 900  # Binance caps at 1024 streams/connection; leave headroom
ORDERBOOK_DEPTH = 20
ORDERBOOK_SPEED_MS = 100


def _parse_levels(raw: list) -> list[tuple[float, float]]:
    return [(float(p), float(q)) for p, q in raw]


def _parse_spot_ticker(raw_symbol_upper: str, norm_symbol: str, data: dict) -> Tick | None:
    last = data.get("c")
    if last is None:
        return None
    return Tick(
        exchange="binance",
        raw_symbol=raw_symbol_upper,
        norm_symbol=norm_symbol,
        market_type=MarketType.SPOT,
        last_price=float(last),
        bid_price=float(data["b"]) if data.get("b") is not None else None,
        ask_price=float(data["a"]) if data.get("a") is not None else None,
        # "q" is quote-asset volume (e.g. USDT for *-USDT pairs), not "v" which is
        # base-asset (token) volume -- see Binance's individual symbol ticker stream docs.
        volume_24h=float(data["q"]) if data.get("q") is not None else None,
        ts_exchange=data.get("E"),
    )


def _parse_futures_ticker(raw_symbol_upper: str, norm_symbol: str, data: dict) -> Tick | None:
    last = data.get("c")
    if last is None:
        return None
    return Tick(
        exchange="binance",
        raw_symbol=raw_symbol_upper,
        norm_symbol=norm_symbol,
        market_type=MarketType.PERP,
        last_price=float(last),
        # "q" is quote-asset volume, same convention as the spot ticker stream.
        volume_24h=float(data["q"]) if data.get("q") is not None else None,
        ts_exchange=data.get("E"),
    )


def _parse_mark_price(raw_symbol_upper: str, norm_symbol: str, data: dict) -> Tick | None:
    mark = data.get("p")
    if mark is None:
        return None
    return Tick(
        exchange="binance",
        raw_symbol=raw_symbol_upper,
        norm_symbol=norm_symbol,
        market_type=MarketType.PERP,
        mark_price=float(mark),
        funding_rate=float(data["r"]) if data.get("r") is not None else None,
        next_funding_time=data.get("T"),
        ts_exchange=data.get("E"),
    )


def _chunk(items: list, size: int) -> list[list]:
    return [items[i : i + size] for i in range(0, len(items), size)]


class BinanceAdapter(ExchangeAdapter):
    name = "binance"
    # Regular-tier taker rates: 0.10% spot, 0.05% USDS-M futures.
    fees = FeeSchedule(spot_taker_pct=0.10, perp_taker_pct=0.05)

    def __init__(self) -> None:
        super().__init__()
        self._connection_count = 0
        self._connected_count = 0

    def _mark_connected(self, delta: int) -> None:
        self._connected_count += delta
        self.connected = 0 < self._connection_count == self._connected_count

    async def _run_once(self, markets: list[MarketMeta], on_tick: OnTick) -> None:
        spot = self.by_market_type(markets, MarketType.SPOT)
        perp = self.by_market_type(markets, MarketType.PERP)
        spot_groups = _chunk(spot, MAX_STREAMS_PER_CONNECTION)  # 1 stream/symbol
        perp_groups = _chunk(perp, MAX_STREAMS_PER_CONNECTION // 2)  # 2 streams/symbol

        self._connection_count = len(spot_groups) + len(perp_groups)
        self._connected_count = 0

        tasks = [asyncio.create_task(self._stream_spot(g, on_tick)) for g in spot_groups]
        tasks += [asyncio.create_task(self._stream_futures(g, on_tick)) for g in perp_groups]
        if not tasks:
            return
        await asyncio.gather(*tasks)

    async def _stream_spot(self, spot: list[MarketMeta], on_tick: OnTick) -> None:
        raw_to_norm = self.raw_to_norm(spot)
        streams = [f"{m.raw_symbol.lower()}@ticker" for m in spot]
        async with websockets.connect(SPOT_WS_URL, ping_interval=180) as ws:
            await self._subscribe(ws, streams)
            self._mark_connected(1)
            self._reset_backoff()
            try:
                async for message in ws:
                    self.last_message_at = time.time()
                    data = orjson.loads(message)
                    if "s" not in data:
                        continue
                    norm = raw_to_norm.get(data["s"])
                    if norm is None:
                        continue
                    tick = _parse_spot_ticker(data["s"], norm, data)
                    if tick:
                        on_tick(tick)
            finally:
                self._mark_connected(-1)

    async def _stream_futures(self, perp: list[MarketMeta], on_tick: OnTick) -> None:
        raw_to_norm = self.raw_to_norm(perp)
        streams = [f"{m.raw_symbol.lower()}@ticker" for m in perp] + [
            f"{m.raw_symbol.lower()}@markPrice@1s" for m in perp
        ]
        async with websockets.connect(FUTURES_WS_URL, ping_interval=180) as ws:
            await self._subscribe(ws, streams)
            self._mark_connected(1)
            self._reset_backoff()
            try:
                async for message in ws:
                    self.last_message_at = time.time()
                    data = orjson.loads(message)
                    if "s" not in data:
                        continue
                    norm = raw_to_norm.get(data["s"])
                    if norm is None:
                        continue
                    event = data.get("e")
                    tick = (
                        _parse_mark_price(data["s"], norm, data)
                        if event == "markPriceUpdate"
                        else _parse_futures_ticker(data["s"], norm, data)
                    )
                    if tick:
                        on_tick(tick)
            finally:
                self._mark_connected(-1)

    @staticmethod
    async def _subscribe(ws, streams: list[str]) -> None:
        for i in range(0, len(streams), SUBSCRIBE_CHUNK_SIZE):
            chunk = streams[i : i + SUBSCRIBE_CHUNK_SIZE]
            await ws.send(orjson.dumps({"method": "SUBSCRIBE", "params": chunk, "id": i + 1}).decode())
            await asyncio.sleep(SUBSCRIBE_INTERVAL_SECONDS)

    async def watch_orderbook(self, market: MarketMeta, on_book: OnOrderBook) -> None:
        url = SPOT_WS_URL if market.market_type == MarketType.SPOT else FUTURES_DEPTH_WS_URL
        stream = f"{market.raw_symbol.lower()}@depth{ORDERBOOK_DEPTH}@{ORDERBOOK_SPEED_MS}ms"

        async def _connection_once() -> None:
            async with websockets.connect(url, ping_interval=180) as ws:
                await ws.send(orjson.dumps({"method": "SUBSCRIBE", "params": [stream], "id": 1}).decode())
                async for message in ws:
                    data = orjson.loads(message)
                    # Spot's partial-depth payload uses "bids"/"asks"; futures'
                    # (still shaped like its diff-depth stream) uses "b"/"a".
                    bids = data.get("bids") or data.get("b")
                    asks = data.get("asks") or data.get("a")
                    if bids is None or asks is None:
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

        await run_with_backoff(f"{self.name} orderbook {market.norm_symbol}", _connection_once)
