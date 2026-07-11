from dataclasses import dataclass, field
from time import time

from app.models.tick import MarketType

# (price, qty)
OrderBookLevel = tuple[float, float]


@dataclass(slots=True)
class OrderBook:
    exchange: str
    norm_symbol: str
    market_type: MarketType
    # Best-first: bids descending by price, asks ascending by price. Top-N only
    # (whatever the exchange's snapshot channel pushes) -- this is a display
    # book, not a full L2 book for order execution.
    bids: list[OrderBookLevel] = field(default_factory=list)
    asks: list[OrderBookLevel] = field(default_factory=list)
    ts: float = 0.0

    def __post_init__(self) -> None:
        if not self.ts:
            self.ts = time()
