from app.config import Settings
from app.engine.spread_engine import SpreadEngine
from app.fees import FeeProvider, FeeSchedule
from app.models.spread import SpreadKind
from app.models.tick import MarketType, Tick
from app.store.market_store import MarketStore


def make_engine(fee_provider: FeeProvider | None = None) -> tuple[MarketStore, SpreadEngine]:
    store = MarketStore()
    settings = Settings(stale_after_seconds=15.0)
    return store, SpreadEngine(store, settings, fee_provider)


def test_spot_spot_pairwise_spread():
    store, engine = make_engine()
    store.update(Tick("binance", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=100.0))
    store.update(Tick("bybit", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=101.0))

    rows = engine.compute_all()
    spot_rows = [r for r in rows if r.kind == SpreadKind.SPOT_SPOT]
    assert len(spot_rows) == 1
    row = spot_rows[0]
    assert row.exchange_a == "binance"
    assert row.exchange_b == "bybit"
    assert row.price_a == 100.0
    assert row.price_b == 101.0
    assert abs(row.spread_pct - 1.0) < 1e-9


def test_single_exchange_symbol_produces_no_cross_rows():
    store, engine = make_engine()
    store.update(Tick("binance", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=100.0))

    rows = engine.compute_all()
    assert rows == []


def test_perp_spot_same_exchange():
    store, engine = make_engine()
    store.update(Tick("binance", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=100.0))
    store.update(
        Tick("binance", "BTCUSDT", "BTC/USDT:USDT", MarketType.PERP, last_price=100.5, mark_price=100.4)
    )

    rows = engine.compute_all()
    # perp ("BTC/USDT:USDT") and spot ("BTC/USDT") have different ccxt norm_symbols
    # but the same base/quote, so the engine must still match them for perp-spot.
    perp_spot_rows = [r for r in rows if r.kind == SpreadKind.PERP_SPOT]
    assert len(perp_spot_rows) == 1
    assert {perp_spot_rows[0].exchange_a, perp_spot_rows[0].exchange_b} == {"binance"}
    assert abs(perp_spot_rows[0].spread_pct - 0.5) < 1e-9

    basis_rows = [r for r in rows if r.kind == SpreadKind.BASIS]
    assert len(basis_rows) == 1
    assert basis_rows[0].exchange_a == "binance"
    assert abs(basis_rows[0].spread_pct - ((100.5 - 100.4) / 100.4 * 100)) < 1e-9


def test_funding_pairwise_spread():
    store, engine = make_engine()
    store.update(
        Tick("binance", "BTCUSDT", "BTC/USDT:USDT", MarketType.PERP, last_price=100.0, funding_rate=-0.02)
    )
    store.update(
        Tick("bybit", "BTCUSDT", "BTC/USDT:USDT", MarketType.PERP, last_price=100.1, funding_rate=-0.01)
    )

    rows = engine.compute_all()
    funding_rows = [r for r in rows if r.kind == SpreadKind.FUNDING]
    assert len(funding_rows) == 1
    row = funding_rows[0]
    # long the more negative funding rate (binance, -2%), short the less negative (bybit, -1%)
    assert row.exchange_a == "binance"
    assert row.exchange_b == "bybit"
    assert abs(row.spread_abs - 0.01) < 1e-9
    assert abs(row.spread_pct - 1.0) < 1e-9


def test_funding_pairwise_skips_missing_rate():
    store, engine = make_engine()
    store.update(Tick("binance", "BTCUSDT", "BTC/USDT:USDT", MarketType.PERP, last_price=100.0, funding_rate=-0.02))
    store.update(Tick("bybit", "BTCUSDT", "BTC/USDT:USDT", MarketType.PERP, last_price=100.1))

    rows = engine.compute_all()
    assert [r for r in rows if r.kind == SpreadKind.FUNDING] == []


def test_perp_perp_pairwise_funding_diff_is_informational_only():
    store, engine = make_engine()
    # long binance (lower price, pays -0.02 funding i.e. gets paid), short bybit
    # (higher price, pays -0.01 funding). We pay lo's funding and collect hi's.
    store.update(
        Tick("binance", "BTCUSDT", "BTC/USDT:USDT", MarketType.PERP, last_price=100.0, funding_rate=-0.02)
    )
    store.update(
        Tick("bybit", "BTCUSDT", "BTC/USDT:USDT", MarketType.PERP, last_price=100.1, funding_rate=-0.01)
    )

    rows = engine.compute_all()
    row = next(r for r in rows if r.kind == SpreadKind.PERP_PERP)
    assert row.exchange_a == "binance"
    assert row.exchange_b == "bybit"
    # (hi.funding_rate - lo.funding_rate) * 100 = (-0.01 - (-0.02)) * 100
    assert abs(row.funding_diff_pct - 1.0) < 1e-9
    # funding is informational only -- it does not affect net_spread_pct
    assert abs(row.net_spread_pct - (row.spread_pct - row.fee_pct)) < 1e-9


def test_zero_spread_is_dropped():
    store, engine = make_engine()
    store.update(Tick("binance", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=100.0))
    store.update(Tick("bybit", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=100.0))

    rows = engine.compute_all()
    assert rows == []


def test_spread_below_min_threshold_is_dropped():
    store, engine = make_engine()
    store.update(Tick("binance", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=100.0))
    # 0.005% gross, under the 0.01% floor
    store.update(Tick("bybit", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=100.005))

    rows = engine.compute_all()
    assert rows == []


def test_spread_at_min_threshold_is_kept():
    store, engine = make_engine()
    store.update(Tick("binance", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=100.0))
    store.update(Tick("bybit", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=100.01))

    rows = engine.compute_all()
    assert len(rows) == 1
    assert abs(rows[0].net_spread_pct - 0.01) < 1e-9


def test_implausible_spread_is_dropped():
    store, engine = make_engine()
    # same symbol string on both exchanges but wildly different prices, e.g. a
    # ticker mixup rather than a real cross-exchange spread
    store.update(Tick("binance", "SHIBUSDT", "SHIB/USDT", MarketType.SPOT, last_price=0.00001))
    store.update(Tick("bybit", "SHIBUSDT", "SHIB/USDT", MarketType.SPOT, last_price=1.0))

    rows = engine.compute_all()
    assert rows == []


def test_fees_reduce_net_spread():
    fee_provider = FeeProvider({"binance": FeeSchedule(spot_taker_pct=0.1), "bybit": FeeSchedule(spot_taker_pct=0.1)})
    store, engine = make_engine(fee_provider)
    store.update(Tick("binance", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=100.0))
    store.update(Tick("bybit", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=100.5))

    rows = engine.compute_all()
    assert len(rows) == 1
    row = rows[0]
    assert abs(row.spread_pct - 0.5) < 1e-9
    # round trip (open + close) on both legs: 2 * (0.1 + 0.1)
    assert abs(row.fee_pct - 0.4) < 1e-9
    assert abs(row.net_spread_pct - 0.1) < 1e-9


def test_fees_can_make_spread_unprofitable_and_filtered():
    fee_provider = FeeProvider({"binance": FeeSchedule(spot_taker_pct=0.5), "bybit": FeeSchedule(spot_taker_pct=0.5)})
    store, engine = make_engine(fee_provider)
    store.update(Tick("binance", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=100.0))
    store.update(Tick("bybit", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=100.5))

    rows = engine.compute_all()
    assert rows == []


def test_basis_fee_round_trip_clamped_at_zero():
    fee_provider = FeeProvider({"binance": FeeSchedule(perp_taker_pct=0.5)})
    store, engine = make_engine(fee_provider)
    store.update(
        Tick("binance", "BTCUSDT", "BTC/USDT:USDT", MarketType.PERP, last_price=100.5, mark_price=100.4)
    )

    rows = engine.compute_all()
    # gross basis is ~0.1%, well under the 1% round-trip fee, so it's fully eaten
    assert [r for r in rows if r.kind == SpreadKind.BASIS] == []


def test_basis_short_direction_funding_diff_is_informational_only():
    store, engine = make_engine()
    # last (100.5) > mark (100.0): perp is rich, so we'd short it. Positive
    # funding is collected by shorts, so funding_diff_pct is positive -- but
    # it's informational only and does not affect net_spread_pct.
    store.update(
        Tick(
            "binance",
            "BTCUSDT",
            "BTC/USDT:USDT",
            MarketType.PERP,
            last_price=100.5,
            mark_price=100.0,
            funding_rate=0.001,
        )
    )

    rows = engine.compute_all()
    row = next(r for r in rows if r.kind == SpreadKind.BASIS)
    assert abs(row.spread_pct - 0.5) < 1e-9
    assert abs(row.funding_diff_pct - 0.1) < 1e-9
    assert abs(row.net_spread_pct - 0.5) < 1e-9


def test_basis_long_direction_funding_diff_is_informational_only():
    store, engine = make_engine()
    # last (100.0) < mark (100.5): perp is cheap, so we'd go long. Positive
    # funding is paid by longs, so funding_diff_pct is negative -- but it's
    # informational only and does not affect net_spread_pct.
    store.update(
        Tick(
            "binance",
            "BTCUSDT",
            "BTC/USDT:USDT",
            MarketType.PERP,
            last_price=100.0,
            mark_price=100.5,
            funding_rate=0.001,
        )
    )

    rows = engine.compute_all()
    row = next(r for r in rows if r.kind == SpreadKind.BASIS)
    assert abs(row.spread_pct - (-0.5 / 100.5 * 100)) < 1e-9
    assert abs(row.funding_diff_pct - (-0.1)) < 1e-9
    assert abs(row.net_spread_pct - row.spread_pct) < 1e-9


def test_stale_tick_flagged():
    store, engine = make_engine()
    old_tick = Tick("binance", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=100.0, ts_local=0.0)
    store.update(old_tick)
    store.update(Tick("bybit", "BTCUSDT", "BTC/USDT", MarketType.SPOT, last_price=101.0))

    rows = engine.compute_all()
    assert len(rows) == 1
    assert rows[0].is_stale is True
