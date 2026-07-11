import asyncio
import logging
from collections.abc import Callable

from app.adapters.base import ExchangeAdapter, OnOrderBook
from app.models.orderbook import OrderBook
from app.models.tick import MarketType
from app.store.orderbook_store import OrderBookStore
from app.symbols.discovery import MarketMeta

logger = logging.getLogger(__name__)

SubKey = tuple[str, str, MarketType]  # (exchange, norm_symbol, market_type)
Unsubscribe = Callable[[], None]


class OrderBookHub:
    """Refcounted on-demand order-book subscription multiplexer. Nothing
    subscribes eagerly here (unlike the startup ticker feeds) -- a detail page
    opening a symbol is the only thing that ever triggers a watch_orderbook
    connection, and the last viewer leaving tears it back down."""

    def __init__(self, adapters: list[ExchangeAdapter], market_metas: dict[str, list[MarketMeta]]) -> None:
        self._adapters = {a.name: a for a in adapters}
        # Kept as a reference, not a copy -- main.py populates this dict
        # incrementally during startup discovery, but the hub is only ever
        # queried later (once a detail page subscribes), by which point it's
        # fully populated.
        self._market_metas = market_metas
        self._tasks: dict[SubKey, asyncio.Task] = {}
        self._subscribers: dict[SubKey, list[OnOrderBook]] = {}
        self.store = OrderBookStore()

    def _find_market(self, exchange: str, norm_symbol: str, market_type: MarketType) -> MarketMeta | None:
        for m in self._market_metas.get(exchange, []):
            if m.norm_symbol == norm_symbol and m.market_type == market_type:
                return m
        return None

    def subscribe(
        self, exchange: str, norm_symbol: str, market_type: MarketType, on_update: OnOrderBook
    ) -> Unsubscribe | None:
        """Returns None if (exchange, symbol, market) can't be resolved --
        unknown exchange, or that exchange doesn't quote this symbol/market --
        so callers can skip it rather than fail the whole request."""
        adapter = self._adapters.get(exchange)
        if adapter is None:
            return None
        market = self._find_market(exchange, norm_symbol, market_type)
        if market is None:
            return None

        key: SubKey = (exchange, norm_symbol, market_type)
        subs = self._subscribers.setdefault(key, [])
        subs.append(on_update)

        if key not in self._tasks:
            self._tasks[key] = asyncio.create_task(self._run(adapter, market, key))

        def _unsubscribe() -> None:
            live = self._subscribers.get(key)
            if live is None or on_update not in live:
                return
            live.remove(on_update)
            if not live:
                self._subscribers.pop(key, None)
                task = self._tasks.pop(key, None)
                if task is not None:
                    task.cancel()

        return _unsubscribe

    async def _run(self, adapter: ExchangeAdapter, market: MarketMeta, key: SubKey) -> None:
        def _on_book(book: OrderBook) -> None:
            self.store.update(book)
            for cb in list(self._subscribers.get(key, [])):
                cb(book)

        try:
            await adapter.watch_orderbook(market, _on_book)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("orderbook hub: %s watch task crashed", key)

    async def shutdown(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
