from dataclasses import dataclass, field
from enum import Enum
from time import time


class MarketType(str, Enum):
    SPOT = "spot"
    PERP = "perp"


@dataclass(slots=True)
class Tick:
    exchange: str
    raw_symbol: str
    norm_symbol: str
    market_type: MarketType
    last_price: float | None = None
    bid_price: float | None = None
    ask_price: float | None = None
    volume_24h: float | None = None
    mark_price: float | None = None
    funding_rate: float | None = None
    next_funding_time: float | None = None
    ts_exchange: float | None = None
    ts_local: float = field(default_factory=time)

    def merge(self, other: "Tick") -> "Tick":
        """Merge fields from a newer partial tick, keeping non-None values from other."""
        for f in (
            "last_price",
            "bid_price",
            "ask_price",
            "volume_24h",
            "mark_price",
            "funding_rate",
            "next_funding_time",
            "ts_exchange",
        ):
            value = getattr(other, f)
            if value is not None:
                setattr(self, f, value)
        self.ts_local = other.ts_local
        return self
