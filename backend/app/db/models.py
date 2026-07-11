from sqlalchemy import Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class SymbolRecord(Base):
    """Reference catalog of every (exchange, raw_symbol, market_type) this app
    has ever discovered, seeded once at startup from each adapter's ccxt-backed
    market discovery. Independent of MarketStore, which only ever holds the
    latest live tick -- this is the durable "what did we ever see" record."""

    __tablename__ = "symbol_record"
    __table_args__ = (UniqueConstraint("exchange", "raw_symbol", "market_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    exchange: Mapped[str]
    raw_symbol: Mapped[str]
    norm_symbol: Mapped[str]
    base: Mapped[str]
    quote: Mapped[str]
    settle: Mapped[str | None]
    market_type: Mapped[str]


class TickHistory(Base):
    """Throttled time series of ticks, sampled at most once every
    settings.history_sample_interval_seconds per (exchange, norm_symbol,
    market_type) -- see app/db/writer.py. Powers the detail page's per-exchange
    price chart."""

    __tablename__ = "tick_history"
    __table_args__ = (Index("ix_tick_history_lookup", "norm_symbol", "exchange", "market_type", "ts"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    exchange: Mapped[str]
    norm_symbol: Mapped[str]
    market_type: Mapped[str]
    last_price: Mapped[float | None]
    bid_price: Mapped[float | None]
    ask_price: Mapped[float | None]
    mark_price: Mapped[float | None]
    funding_rate: Mapped[float | None]
    volume_24h: Mapped[float | None]
    ts: Mapped[float]


class SpreadSnapshot(Base):
    """Coarse (settings.spread_snapshot_interval_seconds) periodic sample of
    computed SpreadEngine rows, so a symbol's spread history is recoverable
    later even though SpreadEngine itself never persists anything."""

    __tablename__ = "spread_snapshot"
    __table_args__ = (Index("ix_spread_snapshot_lookup", "symbol", "kind", "ts"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str]
    symbol: Mapped[str]
    exchange_a: Mapped[str]
    market_a: Mapped[str]
    exchange_b: Mapped[str | None]
    market_b: Mapped[str | None]
    spread_pct: Mapped[float]
    net_spread_pct: Mapped[float]
    ts: Mapped[float]
