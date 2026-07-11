from collections import defaultdict
from collections.abc import Iterable

from app.models.tick import MarketType, Tick

StoreKey = tuple[str, MarketType, str]  # (norm_symbol, market_type, exchange)


class MarketStore:
    """In-memory latest-tick store. Single-threaded asyncio access only —
    update() must not await mid-mutation."""

    def __init__(self) -> None:
        self._data: dict[StoreKey, Tick] = {}
        self._by_symbol: dict[str, set[StoreKey]] = defaultdict(set)

    def update(self, tick: Tick) -> None:
        key: StoreKey = (tick.norm_symbol, tick.market_type, tick.exchange)
        existing = self._data.get(key)
        if existing is not None:
            existing.merge(tick)
        else:
            self._data[key] = tick
            self._by_symbol[tick.norm_symbol].add(key)

    def get(self, key: StoreKey) -> Tick | None:
        return self._data.get(key)

    def snapshot_for_symbol(self, norm_symbol: str) -> list[Tick]:
        return [self._data[k] for k in self._by_symbol.get(norm_symbol, ()) if k in self._data]

    def all_symbols(self) -> Iterable[str]:
        return list(self._by_symbol.keys())

    def all_ticks(self) -> list[Tick]:
        return list(self._data.values())

    def exchanges_seen(self) -> set[str]:
        return {k[2] for k in self._data.keys()}
