"""Throwaway profiling harness for SpreadEngine.compute_all() -- not part of
the app, not committed. Populates a MarketStore with real discovered market
metadata (so symbol/exchange overlap cardinality matches production exactly)
but synthetic, cross-exchange-consistent prices (so spread magnitudes and
filter pass-rates are realistic too), then profiles compute_all() both for
wall-clock timing and hot-path breakdown.
"""

import cProfile
import io
import pstats
import random
import statistics
import time

from app.adapters.registry import ADAPTER_CLASSES
from app.config import settings
from app.engine.spread_engine import SpreadEngine
from app.fees import FeeProvider
from app.models.tick import MarketType, Tick
from app.store.market_store import MarketStore
from app.symbols.discovery import discover_markets

random.seed(42)

print("Discovering real market metadata from all enabled exchanges (ccxt REST)...")
all_metas = []
for exchange_id in settings.enabled_exchanges:
    metas = discover_markets(exchange_id, settings.allowed_quotes)
    print(f"  {exchange_id}: {len(metas)} markets")
    all_metas.extend(metas)
print(f"Total markets across all exchanges: {len(all_metas)}")

store = MarketStore()
base_prices: dict[str, float] = {}
base_fundings: dict[str, float] = {}


def price_for(meta) -> float:
    key = f"{meta.base}/{meta.quote}"
    if key not in base_prices:
        base_prices[key] = random.uniform(0.0001, 80000)
    base = base_prices[key]
    # Small cross-exchange noise so spreads land in a realistic range,
    # instead of every exchange quoting the exact same price.
    return max(base * (1 + random.gauss(0, 0.003)), 1e-9)


def funding_for(meta) -> float:
    key = f"{meta.base}/{meta.quote}"
    if key not in base_fundings:
        base_fundings[key] = random.gauss(0.0001, 0.0003)
    return base_fundings[key] + random.gauss(0, 0.00005)


for meta in all_metas:
    is_perp = meta.market_type == MarketType.PERP
    price = price_for(meta)
    spread = price * 0.0005
    tick = Tick(
        exchange=meta.exchange,
        raw_symbol=meta.raw_symbol,
        norm_symbol=meta.norm_symbol,
        market_type=meta.market_type,
        last_price=price,
        bid_price=price - spread,
        ask_price=price + spread,
        volume_24h=random.uniform(1_000, 50_000_000),
        mark_price=(price + random.uniform(-spread, spread)) if is_perp else None,
        funding_rate=funding_for(meta) if is_perp else None,
        next_funding_time=(time.time() + random.uniform(0, 8 * 3600)) * 1000 if is_perp else None,
    )
    store.update(tick)

print(f"MarketStore populated: {len(store.all_ticks())} ticks across {len(list(store.all_symbols()))} distinct norm_symbols")

fee_provider = FeeProvider({ex: ADAPTER_CLASSES[ex].fees for ex in settings.enabled_exchanges})
engine = SpreadEngine(store, settings, fee_provider)

# Warm-up call (avoid first-call effects: dict growth amortization, etc.)
rows = engine.compute_all()
print(f"compute_all() produced {len(rows)} passing rows (post-filter) on warm-up call")

N = 30
times = []
for _ in range(N):
    t0 = time.perf_counter()
    engine.compute_all()
    times.append(time.perf_counter() - t0)

times_ms = sorted(t * 1000 for t in times)
budget_ms = settings.broadcast_interval_seconds * 1000
print(f"\n=== Wall-clock timing over {N} calls ===")
print(f"  min:    {times_ms[0]:.2f} ms")
print(f"  median: {statistics.median(times_ms):.2f} ms")
print(f"  mean:   {statistics.mean(times_ms):.2f} ms")
print(f"  p95:    {times_ms[int(N * 0.95)]:.2f} ms")
print(f"  max:    {times_ms[-1]:.2f} ms")
print(f"  budget: {budget_ms:.0f} ms (settings.broadcast_interval_seconds)")
print(f"  mean as % of budget: {statistics.mean(times_ms) / budget_ms * 100:.1f}%")
print(f"  p95 as % of budget:  {times_ms[int(N * 0.95)] / budget_ms * 100:.1f}%")

profiler = cProfile.Profile()
profiler.enable()
for _ in range(10):
    engine.compute_all()
profiler.disable()

print("\n=== cProfile (cumulative time, top 25) ===")
stream = io.StringIO()
pstats.Stats(profiler, stream=stream).sort_stats("cumulative").print_stats(25)
print(stream.getvalue())

print("\n=== cProfile (self/tottime, top 25) ===")
stream2 = io.StringIO()
pstats.Stats(profiler, stream=stream2).sort_stats("tottime").print_stats(25)
print(stream2.getvalue())
