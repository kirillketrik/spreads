from pathlib import Path

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

# Resolved relative to this file rather than the process cwd, so the DB file
# always lands at backend/spreads.db regardless of where uvicorn is launched from.
DB_PATH = Path(__file__).resolve().parent.parent.parent / "spreads.db"

engine = create_async_engine(f"sqlite+aiosqlite:///{DB_PATH}")
async_session = async_sessionmaker(engine, expire_on_commit=False)


@event.listens_for(engine.sync_engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, connection_record) -> None:
    # Default SQLite (rollback-journal, synchronous=FULL) fsyncs on every
    # commit, which can't keep up with this app's write volume (thousands of
    # throttled tick_history rows plus a full spread_snapshot burst every few
    # seconds) -- PersistenceWriter's queue backs up and starts dropping rows
    # under that load. WAL + synchronous=NORMAL is the standard fix for a
    # single-writer, write-heavy workload like this one.
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()


class Base(DeclarativeBase):
    pass


async def create_all() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
