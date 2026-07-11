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

SPOT_WS_URL = "wss://stream.bybit.com/v5/public/spot"
LINEAR_WS_URL = "wss://stream.bybit.com/v5/public/linear"
SUBSCRIBE_CHUNK_SIZE = 10
PING_INTERVAL_SECONDS = 20
ORDERBOOK_DEPTH = 50
ORDERBOOK_TOP_N = 20


def _apply_levels(side: dict[float, float], raw: list) -> None:
    for price_str, qty_str in raw:
        price, qty = float(price_str), float(qty_str)
        if qty == 0:
            side.pop(price, None)
        else:
            side[price] = qty


def _to_float(v) -> float | None:
    return float(v) if v not in (None, "") else None


def _parse_ticker(exchange_symbol: str, norm_symbol: str, market_type: MarketType, data: dict) -> Tick | None:
    last = _to_float(data.get("lastPrice"))
    if last is None:
        return None
    return Tick(
        exchange="bybit",
        raw_symbol=exchange_symbol,
        norm_symbol=norm_symbol,
        market_type=market_type,
        last_price=last,
        bid_price=_to_float(data.get("bid1Price")),
        ask_price=_to_float(data.get("ask1Price")),
        # "turnover24h" is quote-currency turnover (USDT for our allowed quotes);
        # "volume24h" is base-coin (token) volume -- see Bybit's v5 ticker docs.
        volume_24h=_to_float(data.get("turnover24h")),
        mark_price=_to_float(data.get("markPrice")),
        funding_rate=_to_float(data.get("fundingRate")),
        next_funding_time=_to_float(data.get("nextFundingTime")),
    )


class BybitAdapter(ExchangeAdapter):
    name = "bybit"
    # Regular-tier taker rates: 0.10% spot, 0.055% USDT perpetual.
    fees = FeeSchedule(spot_taker_pct=0.10, perp_taker_pct=0.055)

    async def _run_once(self, markets: list[MarketMeta], on_tick: OnTick) -> None:
        spot = self.by_market_type(markets, MarketType.SPOT)
        perp = self.by_market_type(markets, MarketType.PERP)
        tasks = []
        if spot:
            tasks.append(asyncio.create_task(self._stream(SPOT_WS_URL, spot, MarketType.SPOT, on_tick)))
        if perp:
            tasks.append(asyncio.create_task(self._stream(LINEAR_WS_URL, perp, MarketType.PERP, on_tick)))
        if not tasks:
            return
        await asyncio.gather(*tasks)

    async def _stream(
        self, url: str, markets: list[MarketMeta], market_type: MarketType, on_tick: OnTick
    ) -> None:
        raw_to_norm = self.raw_to_norm(markets)
        topics = [f"tickers.{m.raw_symbol}" for m in markets]
        async with websockets.connect(url, ping_interval=None) as ws:
            await self._subscribe(ws, topics)
            self.connected = True
            self._reset_backoff()
            ping_task = asyncio.create_task(self._ping_loop(ws))
            try:
                async for message in ws:
                    self.last_message_at = time.time()
                    msg = orjson.loads(message)
                    topic = msg.get("topic", "")
                    if not topic.startswith("tickers."):
                        continue
                    data = msg.get("data")
                    if not data:
                        continue
                    exchange_symbol = data.get("symbol")
                    norm = raw_to_norm.get(exchange_symbol)
                    if norm is None:
                        continue
                    tick = _parse_ticker(exchange_symbol, norm, market_type, data)
                    if tick:
                        on_tick(tick)
            finally:
                ping_task.cancel()

    @staticmethod
    async def _ping_loop(ws) -> None:
        try:
            while True:
                await asyncio.sleep(PING_INTERVAL_SECONDS)
                await ws.send(orjson.dumps({"op": "ping"}).decode())
        except asyncio.CancelledError:
            pass

    @staticmethod
    async def _subscribe(ws, topics: list[str]) -> None:
        for i in range(0, len(topics), SUBSCRIBE_CHUNK_SIZE):
            chunk = topics[i : i + SUBSCRIBE_CHUNK_SIZE]
            await ws.send(orjson.dumps({"op": "subscribe", "args": chunk}).decode())
            await asyncio.sleep(0.15)

    async def watch_orderbook(self, market: MarketMeta, on_book: OnOrderBook) -> None:
        url = SPOT_WS_URL if market.market_type == MarketType.SPOT else LINEAR_WS_URL
        topic = f"orderbook.{ORDERBOOK_DEPTH}.{market.raw_symbol}"

        async def _connection_once() -> None:
            # Bybit's orderbook topic only ever pushes a snapshot then deltas
            # (no periodic re-snapshot), so the book must be maintained locally
            # -- unlike every other exchange's order-book channel here.
            bids: dict[float, float] = {}
            asks: dict[float, float] = {}
            async with websockets.connect(url, ping_interval=None) as ws:
                await ws.send(orjson.dumps({"op": "subscribe", "args": [topic]}).decode())
                ping_task = asyncio.create_task(self._ping_loop(ws))
                try:
                    async for message in ws:
                        msg = orjson.loads(message)
                        if msg.get("topic") != topic:
                            continue
                        msg_type = msg.get("type")
                        data = msg.get("data")
                        if not data:
                            continue
                        if msg_type == "snapshot":
                            bids.clear()
                            asks.clear()
                        _apply_levels(bids, data.get("b") or [])
                        _apply_levels(asks, data.get("a") or [])
                        top_bids = sorted(bids.items(), key=lambda kv: -kv[0])[:ORDERBOOK_TOP_N]
                        top_asks = sorted(asks.items(), key=lambda kv: kv[0])[:ORDERBOOK_TOP_N]
                        on_book(
                            OrderBook(
                                exchange=self.name,
                                norm_symbol=market.norm_symbol,
                                market_type=market.market_type,
                                bids=scale_levels(top_bids, market.contract_size),
                                asks=scale_levels(top_asks, market.contract_size),
                            )
                        )
                finally:
                    ping_task.cancel()

        await run_with_backoff(f"{self.name} orderbook {market.norm_symbol}", _connection_once)
