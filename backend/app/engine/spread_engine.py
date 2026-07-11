import math
import time
from collections import defaultdict
from itertools import combinations

from app.config import Settings
from app.fees import FeeProvider
from app.models.spread import SpreadKind, SpreadRow
from app.models.tick import MarketType, Tick
from app.store.market_store import MarketStore


def _row_id(*parts: str) -> str:
    # A plain join is stable and collision-free for this data (kind/symbol/
    # exchange names never contain "|") -- SHA1 was cryptographic-strength
    # overkill for what's just an internal cache key, and its per-row cost
    # was significant at full combinatorial scale (profiled: ~1.2s of an
    # 8.4s/10-calls run, i.e. across every candidate pair, not just the ones
    # that survive filtering).
    return "|".join(parts)


def _base_quote_key(norm_symbol: str) -> str:
    """Strips the ':SETTLE' suffix ccxt appends to contract symbols, so a perp
    ("BTC/USDT:USDT") and its spot counterpart ("BTC/USDT") group together."""
    return norm_symbol.split(":")[0]


# A real cross-exchange/fair-price/funding spread never gets remotely this large;
# rows past this are two different coins that share a symbol string across
# exchanges (a stale/rebranded ticker, a listing mixup, etc.), not a tradeable spread.
MAX_PLAUSIBLE_SPREAD_PCT = 1000.0

# Anything below this is noise, not a tradeable signal.
MIN_PLAUSIBLE_SPREAD_PCT = 0.01


class SpreadEngine:
    def __init__(self, store: MarketStore, settings: Settings, fee_provider: FeeProvider | None = None) -> None:
        self.store = store
        self.settings = settings
        self.fee_provider = fee_provider or FeeProvider()
        # row id -> first-seen timestamp. Cleared whenever a row's id drops out
        # of the passing set, so a later reappearance is treated as new again.
        self._first_seen: dict[str, float] = {}

    def _is_stale(self, tick: Tick) -> bool:
        return (time.time() - tick.ts_local) > self.settings.stale_after_seconds

    def _taker_fee_pct(self, tick: Tick) -> float:
        return self.fee_provider.get(tick.exchange).taker_pct(tick.market_type)

    def compute_all(self) -> list[SpreadRow]:
        rows: list[SpreadRow] = []
        ticks = self.store.all_ticks()

        # exact-norm_symbol grouping: correct for spot-spot and perp-perp, since
        # both sides share the same market type and therefore the same ccxt symbol shape.
        by_norm_symbol: dict[str, list[Tick]] = defaultdict(list)
        # base/quote grouping (settle-agnostic): needed for perp-vs-spot, since ccxt
        # gives them different symbol strings for the same underlying instrument.
        by_base_quote: dict[str, list[Tick]] = defaultdict(list)
        for t in ticks:
            by_norm_symbol[t.norm_symbol].append(t)
            by_base_quote[_base_quote_key(t.norm_symbol)].append(t)

        for norm_symbol, group in by_norm_symbol.items():
            spot_ticks = [t for t in group if t.market_type == MarketType.SPOT]
            perp_ticks = [t for t in group if t.market_type == MarketType.PERP]
            rows += self._pairwise(norm_symbol, spot_ticks, SpreadKind.SPOT_SPOT)
            rows += self._pairwise(norm_symbol, perp_ticks, SpreadKind.PERP_PERP)
            rows += self._basis(norm_symbol, perp_ticks)
            rows += self._funding(norm_symbol, perp_ticks)

        for key, group in by_base_quote.items():
            spot_ticks = [t for t in group if t.market_type == MarketType.SPOT]
            perp_ticks = [t for t in group if t.market_type == MarketType.PERP]
            rows += self._cross(key, perp_ticks, spot_ticks)

        passing = [r for r in rows if self._passes_filters(r)]
        self._stamp_first_seen(passing)
        return passing

    def _stamp_first_seen(self, rows: list[SpreadRow]) -> None:
        now = time.time()
        current_ids = {r.id for r in rows}
        for stale_id in self._first_seen.keys() - current_ids:
            del self._first_seen[stale_id]
        for r in rows:
            r.ts = self._first_seen.setdefault(r.id, now)

    @staticmethod
    def _passes_filters(row: SpreadRow) -> bool:
        # BASIS is the one signed kind (last can sit above or below mark), so
        # direction is preserved and filtered on magnitude. The rest are
        # gross-nonnegative-by-construction; once fees are netted out a
        # non-positive result just means "not a profitable trade anymore".
        value = abs(row.net_spread_pct) if row.kind == SpreadKind.BASIS else row.net_spread_pct
        return MIN_PLAUSIBLE_SPREAD_PCT <= value <= MAX_PLAUSIBLE_SPREAD_PCT

    def _pairwise(self, symbol: str, ticks: list[Tick], kind: SpreadKind) -> list[SpreadRow]:
        rows: list[SpreadRow] = []
        exchange_count = len({t.exchange for t in ticks})
        for t1, t2 in combinations(ticks, 2):
            if t1.last_price is None or t2.last_price is None:
                continue
            lo, hi = (t1, t2) if t1.last_price <= t2.last_price else (t2, t1)
            if lo.last_price <= 0:
                continue
            spread_abs = hi.last_price - lo.last_price
            spread_pct = spread_abs / lo.last_price * 100
            # Round trip on both legs: you open both sides now, and eventually
            # close both to realize the captured spread.
            fee_pct = 2 * (self._taker_fee_pct(lo) + self._taker_fee_pct(hi))
            net_spread_pct = spread_pct - fee_pct
            # Fast rejection gate on cheap floats, before paying for row
            # construction (id join, dataclass init, staleness time.time()
            # calls, ...) -- profiling showed only ~3.5% of candidate pairs
            # ever survive _passes_filters, so checking the same threshold
            # this early skips that cost for the other ~96.5%. Mirrors
            # _passes_filters' non-BASIS branch exactly (this kind is always
            # SPOT_SPOT or PERP_PERP, never BASIS, so no abs() here).
            if not (MIN_PLAUSIBLE_SPREAD_PCT <= net_spread_pct <= MAX_PLAUSIBLE_SPREAD_PCT):
                continue
            # We're long on lo and short on hi, so we pay lo's funding (if
            # positive) and collect hi's funding (if positive) each interval.
            # Informational only -- not folded into net_spread_pct, since
            # funding recurs every interval while the spread is a one-time
            # capture.
            funding_diff_pct = (
                (hi.funding_rate - lo.funding_rate) * 100
                if lo.funding_rate is not None and hi.funding_rate is not None
                else None
            )
            rows.append(
                SpreadRow(
                    id=_row_id(kind.value, symbol, lo.exchange, hi.exchange),
                    kind=kind,
                    symbol=symbol,
                    exchange_a=lo.exchange,
                    market_a=lo.market_type,
                    price_a=lo.last_price,
                    exchange_b=hi.exchange,
                    market_b=hi.market_type,
                    price_b=hi.last_price,
                    mark_price_a=lo.mark_price,
                    mark_price_b=hi.mark_price,
                    bid_a=lo.bid_price,
                    ask_a=lo.ask_price,
                    bid_b=hi.bid_price,
                    ask_b=hi.ask_price,
                    volume_a=lo.volume_24h,
                    volume_b=hi.volume_24h,
                    spread_abs=spread_abs,
                    spread_pct=spread_pct,
                    fee_pct=fee_pct,
                    net_spread_pct=net_spread_pct,
                    funding_diff_pct=funding_diff_pct,
                    funding_rate_a=lo.funding_rate,
                    funding_rate_b=hi.funding_rate,
                    next_funding_time_a=lo.next_funding_time,
                    next_funding_time_b=hi.next_funding_time,
                    is_stale=self._is_stale(lo) or self._is_stale(hi),
                    exchange_count=exchange_count,
                )
            )
        return rows

    def _cross(self, symbol: str, perp_ticks: list[Tick], spot_ticks: list[Tick]) -> list[SpreadRow]:
        rows: list[SpreadRow] = []
        exchange_count = len({t.exchange for t in perp_ticks} | {t.exchange for t in spot_ticks})
        for perp, spot in ((p, s) for p in perp_ticks for s in spot_ticks):
            if perp.last_price is None or spot.last_price is None or spot.last_price <= 0:
                continue
            spread_abs = perp.last_price - spot.last_price
            spread_pct = abs(spread_abs / spot.last_price * 100)
            lo, hi = (perp, spot) if perp.last_price <= spot.last_price else (spot, perp)
            # Round trip on both legs, same reasoning as _pairwise.
            fee_pct = 2 * (self._taker_fee_pct(lo) + self._taker_fee_pct(hi))
            net_spread_pct = spread_pct - fee_pct
            # Fast rejection gate -- see _pairwise for why. _cross is the
            # single most expensive combinatorial source (full perp x spot
            # cartesian product per base/quote, not a combinations(n, 2)), and
            # cross-market basis is usually tiny, so this is where the gate
            # pays off the most.
            if not (MIN_PLAUSIBLE_SPREAD_PCT <= net_spread_pct <= MAX_PLAUSIBLE_SPREAD_PCT):
                continue
            rows.append(
                SpreadRow(
                    id=_row_id(SpreadKind.PERP_SPOT.value, symbol, perp.exchange, spot.exchange),
                    kind=SpreadKind.PERP_SPOT,
                    symbol=symbol,
                    exchange_a=lo.exchange,
                    market_a=lo.market_type,
                    price_a=lo.last_price,
                    exchange_b=hi.exchange,
                    market_b=hi.market_type,
                    price_b=hi.last_price,
                    bid_a=lo.bid_price,
                    ask_a=lo.ask_price,
                    bid_b=hi.bid_price,
                    ask_b=hi.ask_price,
                    volume_a=lo.volume_24h,
                    volume_b=hi.volume_24h,
                    spread_abs=abs(spread_abs),
                    spread_pct=spread_pct,
                    fee_pct=fee_pct,
                    net_spread_pct=net_spread_pct,
                    funding_rate_a=perp.funding_rate if lo is perp else None,
                    funding_rate_b=perp.funding_rate if hi is perp else None,
                    is_stale=self._is_stale(perp) or self._is_stale(spot),
                    exchange_count=exchange_count,
                )
            )
        return rows

    def _basis(self, symbol: str, perp_ticks: list[Tick]) -> list[SpreadRow]:
        rows: list[SpreadRow] = []
        exchange_count = len({t.exchange for t in perp_ticks if t.last_price is not None and t.mark_price is not None})
        for t in perp_ticks:
            if t.last_price is None or t.mark_price is None or t.mark_price == 0:
                continue
            spread_abs = t.last_price - t.mark_price
            spread_pct = spread_abs / t.mark_price * 100
            # Capturing basis means entering now and exiting once last converges
            # to mark, both on this same exchange -- a round trip, so the fee
            # is paid twice. Clamp at 0 rather than flipping sign once fees
            # exceed the gross basis.
            fee_pct = 2 * self._taker_fee_pct(t)
            if abs(spread_pct) <= fee_pct:
                net_spread_pct = 0.0
            else:
                net_spread_pct = spread_pct - math.copysign(fee_pct, spread_pct)
            # last > mark means the perp is rich, so we'd short it (and collect
            # funding if positive, pay if negative); last < mark means we'd go
            # long (paying funding if positive, collecting if negative) -- the
            # opposite sign. Direction follows spread_pct's sign, same as the
            # position we're actually entering. Informational only -- not
            # folded into net_spread_pct, since funding recurs every interval
            # while the spread is a one-time capture.
            funding_diff_pct = None
            if t.funding_rate is not None and spread_pct != 0:
                direction = 1.0 if spread_pct > 0 else -1.0
                funding_diff_pct = direction * t.funding_rate * 100
            rows.append(
                SpreadRow(
                    id=_row_id(SpreadKind.BASIS.value, symbol, t.exchange),
                    kind=SpreadKind.BASIS,
                    symbol=symbol,
                    exchange_a=t.exchange,
                    market_a=t.market_type,
                    price_a=t.last_price,
                    price_b=t.mark_price,
                    bid_a=t.bid_price,
                    ask_a=t.ask_price,
                    volume_a=t.volume_24h,
                    spread_abs=spread_abs,
                    spread_pct=spread_pct,
                    fee_pct=fee_pct,
                    net_spread_pct=net_spread_pct,
                    funding_diff_pct=funding_diff_pct,
                    funding_rate_a=t.funding_rate,
                    next_funding_time_a=t.next_funding_time,
                    is_stale=self._is_stale(t),
                    exchange_count=exchange_count,
                )
            )
        return rows

    def _funding(self, symbol: str, perp_ticks: list[Tick]) -> list[SpreadRow]:
        """Cross-exchange funding-rate spread: go long the lower (more negative)
        funding rate and short the higher one. The rate you'd pocket per funding
        interval is the difference between the two, always reported positive."""
        rows: list[SpreadRow] = []
        exchange_count = len({t.exchange for t in perp_ticks if t.funding_rate is not None})
        for t1, t2 in combinations(perp_ticks, 2):
            if t1.funding_rate is None or t2.funding_rate is None:
                continue
            long_leg, short_leg = (
                (t1, t2) if t1.funding_rate <= t2.funding_rate else (t2, t1)
            )
            spread_abs = short_leg.funding_rate - long_leg.funding_rate
            spread_pct = spread_abs * 100
            # Round trip on both legs: open long+short to collect the funding
            # differential, then close both out.
            fee_pct = 2 * (self._taker_fee_pct(long_leg) + self._taker_fee_pct(short_leg))
            rows.append(
                SpreadRow(
                    id=_row_id(SpreadKind.FUNDING.value, symbol, long_leg.exchange, short_leg.exchange),
                    kind=SpreadKind.FUNDING,
                    symbol=symbol,
                    exchange_a=long_leg.exchange,
                    market_a=long_leg.market_type,
                    price_a=long_leg.last_price,
                    exchange_b=short_leg.exchange,
                    market_b=short_leg.market_type,
                    price_b=short_leg.last_price,
                    bid_a=long_leg.bid_price,
                    ask_a=long_leg.ask_price,
                    bid_b=short_leg.bid_price,
                    ask_b=short_leg.ask_price,
                    volume_a=long_leg.volume_24h,
                    volume_b=short_leg.volume_24h,
                    spread_abs=spread_abs,
                    spread_pct=spread_pct,
                    fee_pct=fee_pct,
                    net_spread_pct=spread_pct - fee_pct,
                    funding_rate_a=long_leg.funding_rate,
                    funding_rate_b=short_leg.funding_rate,
                    next_funding_time_a=long_leg.next_funding_time,
                    next_funding_time_b=short_leg.next_funding_time,
                    is_stale=self._is_stale(long_leg) or self._is_stale(short_leg),
                    exchange_count=exchange_count,
                )
            )
        return rows
