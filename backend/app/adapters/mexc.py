import asyncio
import logging
import time

import orjson
import websockets

from app.adapters.base import ExchangeAdapter, OnOrderBook, OnTick, scale_levels
from app.adapters.base import run_with_backoff as _shared_run_with_backoff
from app.adapters.mexc_push_pb2 import PushDataV3ApiWrapper
from app.fees import FeeSchedule
from app.models.orderbook import OrderBook
from app.models.tick import MarketType, Tick
from app.symbols.discovery import MarketMeta

logger = logging.getLogger(__name__)

SPOT_WS_URL = "wss://wbs-api.mexc.com/ws"
SWAP_WS_URL = "wss://contract.mexc.com/edge"
# MEXC hard-caps a single spot connection at 30 channel subscriptions. We
# subscribe one miniTicker channel per symbol (last price + volume only --
# bid/ask is display-only elsewhere in this app, not worth doubling MEXC's
# already-high connection count for), so 30 symbols/connection.
SPOT_SYMBOLS_PER_CONNECTION = 30
# MEXC's documented cap is 100 ws messages/sec; stay well under it so
# subscribing thousands of perp symbols at startup doesn't get disconnected.
SUBSCRIBE_INTERVAL_SECONDS = 0.02
# sub.funding.rate is undocumented but empirically fragile at scale: a
# connection subscribed to ~900+ symbols on this channel alone gets dropped
# by MEXC roughly 40s after the last subscribe (reproduced with and without
# sub.ticker sharing the connection); 700 held stable for 100s+ in the same
# test. Stay well under that with dedicated funding-rate connections.
FUNDING_SYMBOLS_PER_CONNECTION = 400
# Spacing between opening successive spot connections, so we don't fire
# dozens of simultaneous TLS handshakes at MEXC when a symbol universe this
# large needs many 30-subscription-capped connections.
CONNECTION_STAGGER_SECONDS = 0.3
PING_INTERVAL_SECONDS = 20


def _to_float(v) -> float | None:
    return float(v) if v not in (None, "") else None


def _chunk(items: list, size: int) -> list[list]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def _mini_ticker_channel(raw_symbol: str) -> str:
    return f"spot@public.miniTicker.v3.api.pb@{raw_symbol}@UTC+8"


ORDERBOOK_DEPTH = 20


def _limit_depth_channel(raw_symbol: str) -> str:
    return f"spot@public.limit.depth.v3.api.pb@{raw_symbol}@{ORDERBOOK_DEPTH}"


def _parse_pb_levels(items) -> list[tuple[float, float]]:
    return [(float(i.price), float(i.quantity)) for i in items]


def _parse_json_levels(raw: list) -> list[tuple[float, float]]:
    # Each level is [price, volume, order_count]; keep price/volume only.
    return [(float(level[0]), float(level[1])) for level in raw]


async def _run_with_backoff(label: str, connection_once, max_backoff_seconds: float = 30.0) -> None:
    backoff_seconds = 1.0
    while True:
        try:
            await connection_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("%s: connection error, reconnecting in %.1fs", label, backoff_seconds)
        else:
            backoff_seconds = 1.0
        await asyncio.sleep(backoff_seconds)
        backoff_seconds = min(backoff_seconds * 2, max_backoff_seconds)


class MEXCAdapter(ExchangeAdapter):
    name = "mexc"
    # Regular-tier (non-MX-discounted) taker rates: 0.05% spot, 0.02% USDT-M futures.
    fees = FeeSchedule(spot_taker_pct=0.05, perp_taker_pct=0.02)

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
        spot_groups = _chunk(spot, SPOT_SYMBOLS_PER_CONNECTION)
        funding_groups = _chunk(perp, FUNDING_SYMBOLS_PER_CONNECTION)

        self._connection_count = len(spot_groups) + len(funding_groups) + (1 if perp else 0)
        self._connected_count = 0

        tasks = [
            asyncio.create_task(self._stream_spot(g, on_tick, i * CONNECTION_STAGGER_SECONDS))
            for i, g in enumerate(spot_groups)
        ]
        if perp:
            tasks.append(asyncio.create_task(self._stream_swap(perp, on_tick)))
        tasks += [
            asyncio.create_task(self._stream_funding(g, on_tick, i * CONNECTION_STAGGER_SECONDS))
            for i, g in enumerate(funding_groups)
        ]
        if not tasks:
            return
        await asyncio.gather(*tasks)

    async def _stream_spot(self, spot: list[MarketMeta], on_tick: OnTick, start_delay: float = 0.0) -> None:
        if start_delay:
            await asyncio.sleep(start_delay)
        raw_to_norm = self.raw_to_norm(spot)
        channels = [_mini_ticker_channel(m.raw_symbol) for m in spot]

        async def _connection_once() -> None:
            async with websockets.connect(SPOT_WS_URL, ping_interval=None) as ws:
                await self._subscribe_spot(ws, channels)
                self._mark_connected(1)
                ping_task = asyncio.create_task(self._ping_loop(ws, {"method": "PING"}))
                try:
                    async for message in ws:
                        self.last_message_at = time.time()
                        if not isinstance(message, bytes):
                            continue  # subscribe ack / PONG, nothing to parse
                        wrapper = PushDataV3ApiWrapper()
                        wrapper.ParseFromString(message)
                        norm = raw_to_norm.get(wrapper.symbol)
                        if norm is None:
                            continue
                        tick = self._parse_spot(wrapper, norm)
                        if tick:
                            on_tick(tick)
                finally:
                    ping_task.cancel()
                    self._mark_connected(-1)

        # MEXC's 30-sub cap means one adapter needs dozens of these
        # connections; an occasional drop on one of them shouldn't tear down
        # every other connection via the top-level ExchangeAdapter.run()
        # backoff, so each connection retries independently here instead.
        await _run_with_backoff(f"{self.name} spot", _connection_once)

    @staticmethod
    def _parse_spot(wrapper: PushDataV3ApiWrapper, norm: str) -> Tick | None:
        if not wrapper.HasField("publicMiniTicker"):
            return None
        mt = wrapper.publicMiniTicker
        last = _to_float(mt.price)
        if last is None:
            return None
        return Tick(
            exchange="mexc",
            raw_symbol=wrapper.symbol,
            norm_symbol=norm,
            market_type=MarketType.SPOT,
            last_price=last,
            # "volume" is quote-currency turnover, "quantity" base-asset
            # volume -- MEXC's miniTicker naming is the reverse of most
            # other exchanges' v/q convention; verified against live data.
            volume_24h=_to_float(mt.volume),
            ts_exchange=float(wrapper.sendTime) if wrapper.sendTime else None,
        )

    async def _stream_swap(self, perp: list[MarketMeta], on_tick: OnTick) -> None:
        raw_to_norm = self.raw_to_norm(perp)

        async def _connection_once() -> None:
            async with websockets.connect(SWAP_WS_URL, ping_interval=None) as ws:
                await self._subscribe_swap(ws, perp)
                self._mark_connected(1)
                ping_task = asyncio.create_task(self._ping_loop(ws, {"method": "ping"}))
                try:
                    async for message in ws:
                        self.last_message_at = time.time()
                        msg = orjson.loads(message)
                        channel = msg.get("channel")
                        data = msg.get("data")
                        if not isinstance(data, dict):
                            continue
                        symbol = data.get("symbol")
                        norm = raw_to_norm.get(symbol)
                        if norm is None:
                            continue
                        tick = self._parse_swap(channel, symbol, norm, data)
                        if tick:
                            on_tick(tick)
                finally:
                    ping_task.cancel()
                    self._mark_connected(-1)

        await _run_with_backoff(f"{self.name} swap", _connection_once)

    @staticmethod
    def _parse_swap(channel: str, symbol: str, norm: str, data: dict) -> Tick | None:
        if channel == "push.ticker":
            last = _to_float(data.get("lastPrice"))
            if last is None:
                return None
            return Tick(
                exchange="mexc",
                raw_symbol=symbol,
                norm_symbol=norm,
                market_type=MarketType.PERP,
                last_price=last,
                bid_price=_to_float(data.get("bid1")),
                ask_price=_to_float(data.get("ask1")),
                # "amount24" is quote-currency turnover; "volume24" is contract count.
                volume_24h=_to_float(data.get("amount24")),
                mark_price=_to_float(data.get("fairPrice")),
                funding_rate=_to_float(data.get("fundingRate")),
                ts_exchange=_to_float(data.get("timestamp")),
            )
        return None

    async def _stream_funding(self, perp: list[MarketMeta], on_tick: OnTick, start_delay: float = 0.0) -> None:
        if start_delay:
            await asyncio.sleep(start_delay)
        raw_to_norm = self.raw_to_norm(perp)

        async def _connection_once() -> None:
            async with websockets.connect(SWAP_WS_URL, ping_interval=None) as ws:
                await self._subscribe_funding(ws, perp)
                self._mark_connected(1)
                ping_task = asyncio.create_task(self._ping_loop(ws, {"method": "ping"}))
                try:
                    async for message in ws:
                        self.last_message_at = time.time()
                        msg = orjson.loads(message)
                        if msg.get("channel") != "push.funding.rate":
                            continue
                        data = msg.get("data")
                        if not isinstance(data, dict):
                            continue
                        norm = raw_to_norm.get(data.get("symbol"))
                        if norm is None:
                            continue
                        tick = self._parse_funding(data.get("symbol"), norm, data)
                        if tick:
                            on_tick(tick)
                finally:
                    ping_task.cancel()
                    self._mark_connected(-1)

        await _run_with_backoff(f"{self.name} funding", _connection_once)

    @staticmethod
    def _parse_funding(symbol: str, norm: str, data: dict) -> Tick | None:
        rate = _to_float(data.get("rate"))
        if rate is None:
            return None
        return Tick(
            exchange="mexc",
            raw_symbol=symbol,
            norm_symbol=norm,
            market_type=MarketType.PERP,
            funding_rate=rate,
            next_funding_time=_to_float(data.get("nextSettleTime")),
        )

    @staticmethod
    async def _ping_loop(ws, ping_message: dict) -> None:
        try:
            while True:
                await asyncio.sleep(PING_INTERVAL_SECONDS)
                await ws.send(orjson.dumps(ping_message).decode())
        except asyncio.CancelledError:
            pass

    @staticmethod
    async def _subscribe_spot(ws, channels: list[str]) -> None:
        await ws.send(orjson.dumps({"method": "SUBSCRIPTION", "params": channels}).decode())

    @staticmethod
    async def _subscribe_swap(ws, perp: list[MarketMeta]) -> None:
        for m in perp:
            await ws.send(orjson.dumps({"method": "sub.ticker", "param": {"symbol": m.raw_symbol}}).decode())
            await asyncio.sleep(SUBSCRIBE_INTERVAL_SECONDS)

    @staticmethod
    async def _subscribe_funding(ws, perp: list[MarketMeta]) -> None:
        for m in perp:
            await ws.send(orjson.dumps({"method": "sub.funding.rate", "param": {"symbol": m.raw_symbol}}).decode())
            await asyncio.sleep(SUBSCRIBE_INTERVAL_SECONDS)

    async def watch_orderbook(self, market: MarketMeta, on_book: OnOrderBook) -> None:
        if market.market_type == MarketType.SPOT:
            await self._watch_spot_orderbook(market, on_book)
        else:
            await self._watch_swap_orderbook(market, on_book)

    async def _watch_spot_orderbook(self, market: MarketMeta, on_book: OnOrderBook) -> None:
        channel = _limit_depth_channel(market.raw_symbol)

        async def _connection_once() -> None:
            async with websockets.connect(SPOT_WS_URL, ping_interval=None) as ws:
                await self._subscribe_spot(ws, [channel])
                ping_task = asyncio.create_task(self._ping_loop(ws, {"method": "PING"}))
                try:
                    async for message in ws:
                        if not isinstance(message, bytes):
                            continue
                        wrapper = PushDataV3ApiWrapper()
                        wrapper.ParseFromString(message)
                        if wrapper.symbol != market.raw_symbol or not wrapper.HasField("publicLimitDepths"):
                            continue
                        depths = wrapper.publicLimitDepths
                        on_book(
                            OrderBook(
                                exchange=self.name,
                                norm_symbol=market.norm_symbol,
                                market_type=MarketType.SPOT,
                                bids=scale_levels(_parse_pb_levels(depths.bids), market.contract_size),
                                asks=scale_levels(_parse_pb_levels(depths.asks), market.contract_size),
                            )
                        )
                finally:
                    ping_task.cancel()

        await _shared_run_with_backoff(f"{self.name} orderbook {market.norm_symbol}", _connection_once)

    async def _watch_swap_orderbook(self, market: MarketMeta, on_book: OnOrderBook) -> None:
        async def _connection_once() -> None:
            async with websockets.connect(SWAP_WS_URL, ping_interval=None) as ws:
                await ws.send(
                    orjson.dumps(
                        {"method": "sub.depth.full", "param": {"symbol": market.raw_symbol, "limit": ORDERBOOK_DEPTH}}
                    ).decode()
                )
                ping_task = asyncio.create_task(self._ping_loop(ws, {"method": "ping"}))
                try:
                    async for message in ws:
                        msg = orjson.loads(message)
                        # MEXC's docs are inconsistent about whether the full-depth
                        # push channel is named "push.depth" or "push.depth.full";
                        # accept either.
                        if msg.get("channel") not in ("push.depth", "push.depth.full"):
                            continue
                        data = msg.get("data")
                        if not isinstance(data, dict) or data.get("symbol", market.raw_symbol) != market.raw_symbol:
                            continue
                        bids = data.get("bids") or []
                        asks = data.get("asks") or []
                        if not bids and not asks:
                            continue
                        on_book(
                            OrderBook(
                                exchange=self.name,
                                norm_symbol=market.norm_symbol,
                                market_type=MarketType.PERP,
                                bids=scale_levels(_parse_json_levels(bids), market.contract_size),
                                asks=scale_levels(_parse_json_levels(asks), market.contract_size),
                            )
                        )
                finally:
                    ping_task.cancel()

        await _shared_run_with_backoff(f"{self.name} orderbook {market.norm_symbol}", _connection_once)
