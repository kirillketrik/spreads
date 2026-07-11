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

# Bitget's V2 API unifies spot and futures under one public gateway; the
# instType in each subscription arg ("SPOT" vs "USDT-FUTURES") picks the market.
WS_URL = "wss://ws.bitget.com/v2/ws/public"
# Docs recommend fewer than 50 channels/connection for stability despite the
# documented 1000-subscription cap.
SUBSCRIBE_CHUNK_SIZE = 50
SUBSCRIBE_INTERVAL_SECONDS = 0.2
PING_INTERVAL_SECONDS = 30


def _parse_levels(raw: list) -> list[tuple[float, float]]:
    return [(float(p), float(q)) for p, q in raw]


def _to_float(v) -> float | None:
    return float(v) if v not in (None, "") else None


def _parse_spot_ticker(inst_id: str, norm_symbol: str, data: dict) -> Tick | None:
    last = _to_float(data.get("lastPr"))
    if last is None:
        return None
    return Tick(
        exchange="bitget",
        raw_symbol=inst_id,
        norm_symbol=norm_symbol,
        market_type=MarketType.SPOT,
        last_price=last,
        bid_price=_to_float(data.get("bidPr")),
        ask_price=_to_float(data.get("askPr")),
        volume_24h=_to_float(data.get("quoteVolume")),
        ts_exchange=_to_float(data.get("ts")),
    )


def _parse_futures_ticker(inst_id: str, norm_symbol: str, data: dict) -> Tick | None:
    last = _to_float(data.get("lastPr"))
    if last is None:
        return None
    return Tick(
        exchange="bitget",
        raw_symbol=inst_id,
        norm_symbol=norm_symbol,
        market_type=MarketType.PERP,
        last_price=last,
        bid_price=_to_float(data.get("bidPr")),
        ask_price=_to_float(data.get("askPr")),
        volume_24h=_to_float(data.get("quoteVolume")),
        mark_price=_to_float(data.get("markPrice")),
        funding_rate=_to_float(data.get("fundingRate")),
        next_funding_time=_to_float(data.get("nextFundingTime")),
        ts_exchange=_to_float(data.get("ts")),
    )


class BitgetAdapter(ExchangeAdapter):
    name = "bitget"
    # Regular-tier taker rates: 0.10% spot, 0.06% USDT-M futures.
    fees = FeeSchedule(spot_taker_pct=0.10, perp_taker_pct=0.06)

    async def _run_once(self, markets: list[MarketMeta], on_tick: OnTick) -> None:
        # Bitget reuses the same raw id (e.g. "BTCUSDT") for a symbol's spot
        # and USDT-futures markets, so a single merged raw_symbol->norm_symbol
        # map would collide; keep them keyed separately and route by the
        # instType Bitget echoes back in each push's `arg`, not by raw id alone.
        spot = self.by_market_type(markets, MarketType.SPOT)
        perp = self.by_market_type(markets, MarketType.PERP)
        raw_to_norm_by_inst_type = {
            "SPOT": self.raw_to_norm(spot),
            "USDT-FUTURES": self.raw_to_norm(perp),
        }

        args: list[dict] = [{"instType": "SPOT", "channel": "ticker", "instId": m.raw_symbol} for m in spot]
        args += [{"instType": "USDT-FUTURES", "channel": "ticker", "instId": m.raw_symbol} for m in perp]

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
                    inst_type = arg.get("instType")
                    raw_to_norm = raw_to_norm_by_inst_type.get(inst_type)
                    if raw_to_norm is None:
                        continue
                    inst_id = arg.get("instId")
                    norm = raw_to_norm.get(inst_id)
                    if norm is None:
                        continue
                    is_perp = inst_type == "USDT-FUTURES"
                    for entry in data:
                        tick = (
                            _parse_futures_ticker(inst_id, norm, entry)
                            if is_perp
                            else _parse_spot_ticker(inst_id, norm, entry)
                        )
                        if tick:
                            on_tick(tick)
            finally:
                ping_task.cancel()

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
        inst_type = "SPOT" if market.market_type == MarketType.SPOT else "USDT-FUTURES"
        arg = {"instType": inst_type, "channel": "books15", "instId": market.raw_symbol}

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
