from app.models.orderbook import OrderBook
from app.models.tick import MarketType

StoreKey = tuple[str, MarketType, str]  # (norm_symbol, market_type, exchange)


class OrderBookStore:
    """Latest-snapshot-only store, keyed like MarketStore. No merge logic --
    every adapter's watch_orderbook emits a full top-N book on each update, so
    a new OrderBook always simply replaces the previous one."""

    def __init__(self) -> None:
        self._data: dict[StoreKey, OrderBook] = {}

    def update(self, book: OrderBook) -> None:
        key: StoreKey = (book.norm_symbol, book.market_type, book.exchange)
        self._data[key] = book

    def get(self, key: StoreKey) -> OrderBook | None:
        return self._data.get(key)
