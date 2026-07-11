import asyncio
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

# KuCoin has no fixed public WS URL: a fresh connection endpoint + token must be
# negotiated per-connection via a REST "bullet" call before connecting.
SPOT_BULLET_URL = "https://api.kucoin.com/api/v1/bullet-public"
FUTURES_BULLET_URL = "https://api-futures.kucoin.com/api/v1/bullet-public"
# Comma-joined symbols per topic string, kept well under KuCoin's 64KB message cap.
SYMBOLS_PER_TOPIC = 50
# KuCoin's real per-connection cap (confirmed live: error 509 "exceed max
# subscription count limitation of 400 per session") counts each symbol inside
# a comma-joined topic as one subscription -- it is NOT a topic-message count.
# Spot subscribes one channel/symbol; perp subscribes two (ticker + instrument),
# so a perp connection can hold half as many symbols for the same budget.
MAX_SUBSCRIPTIONS_PER_CONNECTION = 380
SUBSCRIBE_INTERVAL_SECONDS = 0.15
BULLET_TIMEOUT_SECONDS = 10.0
# The /contract/instrument WS feed's funding.rate payload (period/granularity/
# fundingRate/timestamp) never includes a next-settlement time. The bulk REST
# contracts list does, but as "nextFundingRateTime": a countdown in ms until
# the next settlement, not an absolute timestamp -- so it's computed at poll
# time as now + countdown, and refreshed periodically since it decays.
CONTRACTS_REST_URL = "https://api-futures.kucoin.com/api/v1/contracts/active"
FUNDING_TIME_POLL_INTERVAL_SECONDS = 60.0
FUNDING_TIME_REQUEST_TIMEOUT_SECONDS = 10.0


def _to_float(v) -> float | None:
    return float(v) if v not in (None, "") else None


def _parse_levels(raw: list) -> list[tuple[float, float]]:
    return [(float(p), float(q)) for p, q in raw]


def _topic_groups(symbols: list[str], per_topic: int) -> list[str]:
    return [",".join(symbols[i : i + per_topic]) for i in range(0, len(symbols), per_topic)]


async def _negotiate(bullet_url: str) -> tuple[str, float]:
    """Returns (connect_url, ping_interval_seconds)."""
    async with httpx.AsyncClient(timeout=BULLET_TIMEOUT_SECONDS) as client:
        resp = await client.post(bullet_url)
        resp.raise_for_status()
        data = resp.json()["data"]
    server = data["instanceServers"][0]
    connect_id = uuid_lib.uuid4().hex
    url = f"{server['endpoint']}?token={data['token']}&connectId={connect_id}"
    return url, server["pingInterval"] / 1000


def _parse_spot_snapshot(raw_symbol: str, norm_symbol: str, data: dict) -> Tick | None:
    last = _to_float(data.get("lastTradedPrice"))
    if last is None:
        return None
    return Tick(
        exchange="kucoin",
        raw_symbol=raw_symbol,
        norm_symbol=norm_symbol,
        market_type=MarketType.SPOT,
        last_price=last,
        bid_price=_to_float(data.get("buy")),
        ask_price=_to_float(data.get("sell")),
        volume_24h=_to_float(data.get("volValue")),
        ts_exchange=_to_float(data.get("datetime")),
    )


def _parse_perp_ticker(raw_symbol: str, norm_symbol: str, data: dict) -> Tick | None:
    last = _to_float(data.get("price"))
    if last is None:
        return None
    ts_ns = data.get("ts")
    return Tick(
        exchange="kucoin",
        raw_symbol=raw_symbol,
        norm_symbol=norm_symbol,
        market_type=MarketType.PERP,
        last_price=last,
        bid_price=_to_float(data.get("bestBidPrice")),
        ask_price=_to_float(data.get("bestAskPrice")),
        ts_exchange=ts_ns / 1_000_000 if ts_ns is not None else None,
    )


def _parse_perp_instrument(raw_symbol: str, norm_symbol: str, subject: str, data: dict) -> Tick | None:
    if subject == "mark.index.price":
        mark = _to_float(data.get("markPrice"))
        if mark is None:
            return None
        return Tick(
            exchange="kucoin",
            raw_symbol=raw_symbol,
            norm_symbol=norm_symbol,
            market_type=MarketType.PERP,
            mark_price=mark,
            ts_exchange=_to_float(data.get("timestamp")),
        )
    if subject == "funding.rate":
        rate = _to_float(data.get("fundingRate"))
        if rate is None:
            return None
        return Tick(
            exchange="kucoin",
            raw_symbol=raw_symbol,
            norm_symbol=norm_symbol,
            market_type=MarketType.PERP,
            funding_rate=rate,
            ts_exchange=_to_float(data.get("timestamp")),
        )
    return None


class KuCoinAdapter(ExchangeAdapter):
    name = "kucoin"
    # Regular-tier taker rates: 0.10% spot, 0.06% USDT-margined futures.
    fees = FeeSchedule(spot_taker_pct=0.10, perp_taker_pct=0.06)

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

        # Chunk by symbol count (the actual subscription-budget unit), then
        # build comma-joined topics within each connection's own symbol set.
        spot_conn_groups = self._chunk([m.raw_symbol for m in spot], MAX_SUBSCRIPTIONS_PER_CONNECTION)
        perp_conn_groups = self._chunk([m.raw_symbol for m in perp], MAX_SUBSCRIPTIONS_PER_CONNECTION // 2)

        self._connection_count = len(spot_conn_groups) + len(perp_conn_groups)
        self._connected_count = 0

        spot_raw_to_norm = self.raw_to_norm(spot)
        perp_raw_to_norm = self.raw_to_norm(perp)

        tasks = [
            asyncio.create_task(self._stream_spot(g, spot_raw_to_norm, on_tick)) for g in spot_conn_groups
        ]
        tasks += [
            asyncio.create_task(self._stream_perp(g, perp_raw_to_norm, on_tick)) for g in perp_conn_groups
        ]
        if perp:
            tasks.append(asyncio.create_task(self._poll_funding_time(perp_raw_to_norm, on_tick)))
        if not tasks:
            return
        await asyncio.gather(*tasks)

    async def _poll_funding_time(self, raw_to_norm: dict[str, str], on_tick: OnTick) -> None:
        async with httpx.AsyncClient(timeout=FUNDING_TIME_REQUEST_TIMEOUT_SECONDS) as client:
            while True:
                try:
                    resp = await client.get(CONTRACTS_REST_URL)
                    resp.raise_for_status()
                    now_ms = time.time() * 1000
                    for entry in resp.json().get("data", []):
                        raw_symbol = entry.get("symbol")
                        norm = raw_to_norm.get(raw_symbol)
                        countdown_ms = _to_float(entry.get("nextFundingRateTime"))
                        if norm is None or countdown_ms is None:
                            continue
                        on_tick(
                            Tick(
                                exchange="kucoin",
                                raw_symbol=raw_symbol,
                                norm_symbol=norm,
                                market_type=MarketType.PERP,
                                next_funding_time=now_ms + countdown_ms,
                            )
                        )
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("%s: funding time poll failed", self.name)
                await asyncio.sleep(FUNDING_TIME_POLL_INTERVAL_SECONDS)

    @staticmethod
    def _chunk(items: list, size: int) -> list[list]:
        if not items:
            return []
        return [items[i : i + size] for i in range(0, len(items), size)]

    async def _stream_spot(self, symbols: list[str], raw_to_norm: dict[str, str], on_tick: OnTick) -> None:
        url, ping_interval = await _negotiate(SPOT_BULLET_URL)
        topics = _topic_groups(symbols, SYMBOLS_PER_TOPIC)
        async with websockets.connect(url, ping_interval=None) as ws:
            await self._subscribe(ws, [f"/market/snapshot:{t}" for t in topics])
            self._mark_connected(1)
            self._reset_backoff()
            ping_task = asyncio.create_task(self._ping_loop(ws, ping_interval))
            try:
                async for message in ws:
                    self.last_message_at = time.time()
                    msg = orjson.loads(message)
                    if msg.get("type") == "error":
                        logger.error("%s spot: subscribe error: %s", self.name, message)
                        continue
                    if msg.get("subject") != "trade.snapshot":
                        continue
                    data = msg.get("data", {}).get("data")
                    if not data:
                        continue
                    raw_symbol = data.get("symbol")
                    norm = raw_to_norm.get(raw_symbol)
                    if norm is None:
                        continue
                    tick = _parse_spot_snapshot(raw_symbol, norm, data)
                    if tick:
                        on_tick(tick)
            finally:
                ping_task.cancel()
                self._mark_connected(-1)

    async def _stream_perp(self, symbols: list[str], raw_to_norm: dict[str, str], on_tick: OnTick) -> None:
        url, ping_interval = await _negotiate(FUTURES_BULLET_URL)
        topics = _topic_groups(symbols, SYMBOLS_PER_TOPIC)
        args = [f"/contractMarket/ticker:{t}" for t in topics] + [f"/contract/instrument:{t}" for t in topics]
        async with websockets.connect(url, ping_interval=None) as ws:
            await self._subscribe(ws, args)
            self._mark_connected(1)
            self._reset_backoff()
            ping_task = asyncio.create_task(self._ping_loop(ws, ping_interval))
            try:
                async for message in ws:
                    self.last_message_at = time.time()
                    msg = orjson.loads(message)
                    if msg.get("type") == "error":
                        logger.error("%s perp: subscribe error: %s", self.name, message)
                        continue
                    subject = msg.get("subject")
                    if subject not in ("ticker", "mark.index.price", "funding.rate"):
                        continue
                    data = msg.get("data")
                    if not data:
                        continue
                    # /contractMarket/ticker payloads carry their own "symbol"; the
                    # /contract/instrument feed's mark.index.price/funding.rate
                    # payloads don't -- even for a comma-joined multi-symbol
                    # subscription, KuCoin narrows the *topic* to one symbol per
                    # push, so fall back to parsing it from there.
                    raw_symbol = data.get("symbol") or msg.get("topic", "").rpartition(":")[2]
                    norm = raw_to_norm.get(raw_symbol)
                    if norm is None:
                        continue
                    tick = (
                        _parse_perp_ticker(raw_symbol, norm, data)
                        if subject == "ticker"
                        else _parse_perp_instrument(raw_symbol, norm, subject, data)
                    )
                    if tick:
                        on_tick(tick)
            finally:
                ping_task.cancel()
                self._mark_connected(-1)

    @staticmethod
    async def _ping_loop(ws, ping_interval_seconds: float) -> None:
        try:
            while True:
                await asyncio.sleep(ping_interval_seconds)
                await ws.send(orjson.dumps({"id": str(uuid_lib.uuid4()), "type": "ping"}).decode())
        except asyncio.CancelledError:
            pass

    @staticmethod
    async def _subscribe(ws, topics: list[str]) -> None:
        for topic in topics:
            request = {"id": str(uuid_lib.uuid4()), "type": "subscribe", "topic": topic, "response": True}
            await ws.send(orjson.dumps(request).decode())
            await asyncio.sleep(SUBSCRIBE_INTERVAL_SECONDS)

    async def watch_orderbook(self, market: MarketMeta, on_book: OnOrderBook) -> None:
        is_spot = market.market_type == MarketType.SPOT
        bullet_url = SPOT_BULLET_URL if is_spot else FUTURES_BULLET_URL
        prefix = "/spotMarket/level2Depth5" if is_spot else "/contractMarket/level2Depth5"
        topic = f"{prefix}:{market.raw_symbol}"

        async def _connection_once() -> None:
            url, ping_interval = await _negotiate(bullet_url)
            async with websockets.connect(url, ping_interval=None) as ws:
                await self._subscribe(ws, [topic])
                ping_task = asyncio.create_task(self._ping_loop(ws, ping_interval))
                try:
                    async for message in ws:
                        msg = orjson.loads(message)
                        if msg.get("type") == "error":
                            logger.error("%s orderbook: subscribe error: %s", self.name, message)
                            continue
                        if msg.get("topic") != topic:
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
                finally:
                    ping_task.cancel()

        await run_with_backoff(f"{self.name} orderbook {market.norm_symbol}", _connection_once)
