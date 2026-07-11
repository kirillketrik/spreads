import asyncio
import logging
from abc import ABC, abstractmethod
from collections.abc import Callable

from app.fees import ZERO_FEES, FeeSchedule
from app.models.orderbook import OrderBook, OrderBookLevel
from app.models.tick import MarketType, Tick
from app.symbols.discovery import MarketMeta

logger = logging.getLogger(__name__)

OnTick = Callable[[Tick], None]
OnOrderBook = Callable[[OrderBook], None]


def scale_levels(levels: list[OrderBookLevel], contract_size: float) -> list[OrderBookLevel]:
    """Converts raw (price, qty) levels into base-asset-denominated qty.
    A no-op for the exchanges/markets that already quote size directly in the
    base coin (contract_size == 1.0) -- only OKX/MEXC/KuCoin/Toobit perps
    quote in contracts, per MarketMeta.contract_size's docstring."""
    if contract_size == 1.0:
        return levels
    return [(price, qty * contract_size) for price, qty in levels]


async def run_with_backoff(label: str, connection_once, max_backoff_seconds: float = 30.0) -> None:
    """Reconnect-forever loop shared by every adapter's on-demand
    watch_orderbook -- same shape as ExchangeAdapter.run(), but for a single
    always-on-demand connection rather than one driven by adapter state."""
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


class ExchangeAdapter(ABC):
    name: str
    # Standard (non-VIP) published taker rates; override per-subclass. This is
    # the source main.py reads at startup to build the SpreadEngine's
    # FeeProvider -- see app/fees.py for how a user override or an API-key-
    # fetched rate would later replace this without touching the engine.
    fees: FeeSchedule = ZERO_FEES

    def __init__(self) -> None:
        self.connected: bool = False
        self.last_message_at: float | None = None
        self._backoff_seconds = 1.0
        self._max_backoff_seconds = 30.0

    @abstractmethod
    async def _run_once(self, markets: list[MarketMeta], on_tick: OnTick) -> None:
        """Connect, subscribe, and stream until the connection drops or errors."""
        raise NotImplementedError

    @abstractmethod
    async def watch_orderbook(self, market: MarketMeta, on_book: OnOrderBook) -> None:
        """Stream one symbol's order book on a dedicated connection, opened on
        demand (not at startup, not multiplexed with the ticker streams -- only
        used while a detail page has this symbol open). Runs until cancelled,
        reconnecting with backoff via run_with_backoff."""
        raise NotImplementedError

    async def run(self, markets: list[MarketMeta], on_tick: OnTick) -> None:
        if not markets:
            logger.info("%s: no symbols to subscribe, adapter idle", self.name)
            return
        while True:
            try:
                await self._run_once(markets, on_tick)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("%s: connection error, reconnecting in %.1fs", self.name, self._backoff_seconds)
            self.connected = False
            await asyncio.sleep(self._backoff_seconds)
            self._backoff_seconds = min(self._backoff_seconds * 2, self._max_backoff_seconds)

    def _reset_backoff(self) -> None:
        self._backoff_seconds = 1.0

    @staticmethod
    def by_market_type(markets: list[MarketMeta], market_type: MarketType) -> list[MarketMeta]:
        return [m for m in markets if m.market_type == market_type]

    @staticmethod
    def raw_to_norm(markets: list[MarketMeta]) -> dict[str, str]:
        """Maps raw_symbol (as returned by ccxt's market['id']) to norm_symbol."""
        return {m.raw_symbol: m.norm_symbol for m in markets}

    def health(self) -> dict:
        return {
            "exchange": self.name,
            "connected": self.connected,
            "last_message_at": self.last_message_at,
        }
