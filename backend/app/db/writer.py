import asyncio
import logging
import time

from sqlalchemy import delete, insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.config import Settings
from app.db.base import async_session, engine
from app.db.models import SpreadSnapshot, SymbolRecord, TickHistory
from app.models.spread import SpreadKind, SpreadRow
from app.models.tick import Tick
from app.symbols.discovery import MarketMeta

logger = logging.getLogger(__name__)

# (model, column values) -- kept as plain dicts rather than ORM instances so
# run() can group same-table rows into one executemany-style bulk INSERT
# instead of the ORM unit-of-work's slower one-INSERT-per-object flush.
_QueueItem = tuple[type[TickHistory] | type[SpreadSnapshot], dict]

_BATCH_MAX_SIZE = 2000
_BATCH_MAX_WAIT_SECONDS = 1.0
_PRUNE_INTERVAL_SECONDS = 3600.0


def _rank(r: SpreadRow) -> float:
    # Same rule as the frontend's rankValue: basis is signed (can sit above or
    # below mark), so only the deviation's magnitude ranks it; every other
    # kind is gross-nonnegative-by-construction, so net_spread_pct itself is
    # the ranking value.
    return abs(r.net_spread_pct) if r.kind == SpreadKind.BASIS else r.net_spread_pct


class PersistenceWriter:
    """Consumes ticks/spread rows off an in-memory queue and batches them into
    the DB, so the hot tick-ingest path (MarketStore.update, called directly
    from each adapter's WS message loop) never blocks on a DB write."""

    def __init__(self, settings: Settings, maxsize: int = 50_000) -> None:
        self.settings = settings
        self._queue: asyncio.Queue[_QueueItem] = asyncio.Queue(maxsize=maxsize)
        # Throttle key -> last-persisted-at, so a busy symbol doesn't write a
        # tick_history row on every single WS message.
        self._last_tick_persisted: dict[tuple[str, str, str], float] = {}

    def record_tick(self, tick: Tick) -> None:
        key = (tick.exchange, tick.norm_symbol, tick.market_type.value)
        now = time.time()
        last = self._last_tick_persisted.get(key, 0.0)
        if now - last < self.settings.history_sample_interval_seconds:
            return
        self._last_tick_persisted[key] = now
        self._enqueue(
            TickHistory,
            {
                "exchange": tick.exchange,
                "norm_symbol": tick.norm_symbol,
                "market_type": tick.market_type.value,
                "last_price": tick.last_price,
                "bid_price": tick.bid_price,
                "ask_price": tick.ask_price,
                "mark_price": tick.mark_price,
                "funding_rate": tick.funding_rate,
                "volume_24h": tick.volume_24h,
                "ts": now,
            },
        )

    def record_spread_snapshot(self, rows: list[SpreadRow]) -> None:
        # compute_all() returns every exchange-pair combination per symbol --
        # far more rows than anyone would ever chart. Keep only the best pair
        # per (kind, symbol), the same "one row per symbol" reduction the
        # frontend's own ranking already applies (see rankValue in
        # frontend/app/page.tsx) -- it's both the more useful sample and, not
        # coincidentally, roughly an order of magnitude less write volume.
        now = time.time()
        best: dict[tuple[str, str], SpreadRow] = {}
        for r in rows:
            key = (r.kind.value, r.symbol)
            current = best.get(key)
            if current is None or _rank(r) > _rank(current):
                best[key] = r
        for r in best.values():
            values = {
                "kind": r.kind.value,
                "symbol": r.symbol,
                "exchange_a": r.exchange_a,
                "market_a": r.market_a.value,
                "exchange_b": r.exchange_b,
                "market_b": r.market_b.value if r.market_b else None,
                "spread_pct": r.spread_pct,
                "net_spread_pct": r.net_spread_pct,
                "ts": now,
            }
            if not self._enqueue(SpreadSnapshot, values):
                break

    def _enqueue(self, model: type[TickHistory] | type[SpreadSnapshot], values: dict) -> bool:
        try:
            self._queue.put_nowait((model, values))
            return True
        except asyncio.QueueFull:
            logger.warning("PersistenceWriter: queue full, dropping row(s)")
            return False

    async def seed_symbols(self, metas: list[MarketMeta]) -> None:
        if not metas:
            return
        async with async_session() as session:
            for m in metas:
                stmt = (
                    sqlite_insert(SymbolRecord)
                    .values(
                        exchange=m.exchange,
                        raw_symbol=m.raw_symbol,
                        norm_symbol=m.norm_symbol,
                        base=m.base,
                        quote=m.quote,
                        settle=m.settle,
                        market_type=m.market_type.value,
                    )
                    .on_conflict_do_nothing(index_elements=["exchange", "raw_symbol", "market_type"])
                )
                await session.execute(stmt)
            await session.commit()

    async def run(self) -> None:
        """Batches queued rows and commits them together, forever until cancelled."""
        while True:
            batch: list[_QueueItem] = [await self._queue.get()]
            deadline = time.monotonic() + _BATCH_MAX_WAIT_SECONDS
            while len(batch) < _BATCH_MAX_SIZE:
                timeout = deadline - time.monotonic()
                if timeout <= 0:
                    break
                try:
                    batch.append(await asyncio.wait_for(self._queue.get(), timeout))
                except TimeoutError:
                    break
            by_model: dict[type, list[dict]] = {}
            for model, values in batch:
                by_model.setdefault(model, []).append(values)
            try:
                # A raw Core connection, not an ORM Session -- there are no
                # ORM objects here (ORM identity-map/autoflush bookkeeping
                # would be pure overhead on top of what's already a plain
                # executemany-style bulk insert of dicts).
                async with engine.begin() as conn:
                    for model, rows in by_model.items():
                        await conn.execute(insert(model), rows)
            except Exception:
                logger.exception("PersistenceWriter: failed to commit batch of %d rows", len(batch))

    async def prune_loop(self) -> None:
        while True:
            await asyncio.sleep(_PRUNE_INTERVAL_SECONDS)
            cutoff = time.time() - self.settings.history_retention_hours * 3600
            try:
                async with async_session() as session:
                    await session.execute(delete(TickHistory).where(TickHistory.ts < cutoff))
                    await session.execute(delete(SpreadSnapshot).where(SpreadSnapshot.ts < cutoff))
                    await session.commit()
            except Exception:
                logger.exception("PersistenceWriter: prune failed")


async def spread_snapshot_loop(writer: PersistenceWriter, spread_engine, interval: float) -> None:
    """Periodically samples SpreadEngine.compute_all() into SpreadSnapshot rows.
    Deliberately its own cadence (settings.spread_snapshot_interval_seconds),
    coarser than the 0.5s broadcast loop, so spread history doesn't dwarf tick
    history in the DB."""
    while True:
        try:
            writer.record_spread_snapshot(spread_engine.compute_all())
        except Exception:
            logger.exception("spread_snapshot_loop error")
        await asyncio.sleep(interval)
