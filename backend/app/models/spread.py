from dataclasses import dataclass
from enum import Enum
from time import time

from app.models.tick import MarketType


class SpreadKind(str, Enum):
    SPOT_SPOT = "spot-spot"
    PERP_PERP = "perp-perp"
    PERP_SPOT = "perp-spot"
    BASIS = "basis"
    FUNDING = "funding"


@dataclass(slots=True)
class SpreadRow:
    id: str
    kind: SpreadKind
    symbol: str
    exchange_a: str
    market_a: MarketType
    # Unlike price_b, this has no natural "row doesn't exist" fallback: every
    # other kind guarantees a last_price before constructing a row, but
    # FUNDING rows are keyed on funding_rate alone and can be built before
    # either leg's ticker has arrived.
    price_a: float | None
    exchange_b: str | None = None
    market_b: MarketType | None = None
    price_b: float | None = None
    mark_price_a: float | None = None
    mark_price_b: float | None = None
    bid_a: float | None = None
    ask_a: float | None = None
    bid_b: float | None = None
    ask_b: float | None = None
    volume_a: float | None = None
    volume_b: float | None = None
    spread_abs: float = 0.0
    spread_pct: float = 0.0
    fee_pct: float = 0.0
    net_spread_pct: float = 0.0
    funding_diff_pct: float | None = None
    funding_rate_a: float | None = None
    funding_rate_b: float | None = None
    next_funding_time_a: float | None = None
    next_funding_time_b: float | None = None
    is_stale: bool = False
    # Distinct exchanges quoting this symbol for this spread kind, regardless of
    # which pair ended up as this particular row -- lets the frontend show "N
    # exchanges" even though only the best/filter-matching pair is displayed.
    exchange_count: int = 1
    ts: float = 0.0

    def __post_init__(self) -> None:
        if not self.ts:
            self.ts = time()
