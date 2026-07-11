from dataclasses import dataclass

from app.models.tick import MarketType


@dataclass(slots=True, frozen=True)
class FeeSchedule:
    """Taker fee for one fill, as a percent of notional (e.g. 0.1 == 0.1%).
    Spreads are treated as taker/taker trades since capturing one requires
    immediate execution on both legs."""

    spot_taker_pct: float = 0.0
    perp_taker_pct: float = 0.0

    def taker_pct(self, market_type: MarketType) -> float:
        return self.perp_taker_pct if market_type == MarketType.PERP else self.spot_taker_pct


ZERO_FEES = FeeSchedule()


class FeeProvider:
    """Looks up the FeeSchedule to cost a spread's commissions with, keyed by
    exchange name. Populated from each adapter's published `.fees` at startup
    (see main.py), so today "every exchange's adapter defines its own
    commissions" as-is.

    `set()` is the seam for the two ways this is meant to grow later without
    SpreadEngine or the adapters changing at all: a user typing in their own
    negotiated rate for an exchange, or a fetched-from-API-key VIP fee tier —
    either just calls `fee_provider.set(exchange, schedule)`.
    """

    def __init__(
        self,
        schedules: dict[str, FeeSchedule] | None = None,
        default: FeeSchedule = ZERO_FEES,
    ) -> None:
        self._schedules: dict[str, FeeSchedule] = dict(schedules or {})
        self._default = default

    def get(self, exchange: str) -> FeeSchedule:
        return self._schedules.get(exchange, self._default)

    def set(self, exchange: str, schedule: FeeSchedule) -> None:
        self._schedules[exchange] = schedule
