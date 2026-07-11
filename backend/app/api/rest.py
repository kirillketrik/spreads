import time

from fastapi import APIRouter, Request
from sqlalchemy import select

from app.api.ws import row_to_dict
from app.db.base import async_session
from app.db.models import TickHistory

router = APIRouter()

DEFAULT_HISTORY_HOURS = 6.0
MAX_HISTORY_HOURS = 48.0


@router.get("/api/spreads")
async def get_spreads(request: Request):
    engine = request.app.state.spread_engine
    return {"rows": [row_to_dict(r) for r in engine.compute_all()]}


@router.get("/api/symbols")
async def get_symbols(request: Request):
    store = request.app.state.market_store
    return {"symbols": sorted(store.all_symbols())}


@router.get("/api/exchanges/status")
async def get_exchange_status(request: Request):
    adapters = request.app.state.adapters
    return {"exchanges": [a.health() for a in adapters]}


@router.get("/api/symbols/{symbol:path}/exchanges")
async def get_symbol_exchanges(symbol: str, request: Request):
    """Every (exchange, market_type) currently quoting `symbol`, from the live
    in-memory MarketStore -- powers the detail page's exchange picker."""
    store = request.app.state.market_store
    ticks = store.snapshot_for_symbol(symbol)
    return {
        "exchanges": [
            {
                "exchange": t.exchange,
                "market": t.market_type.value,
                "last": t.last_price,
                "bid": t.bid_price,
                "ask": t.ask_price,
            }
            for t in ticks
        ]
    }


@router.get("/api/history")
async def get_history(symbol: str, market: str, exchanges: str = "", hours: float = DEFAULT_HISTORY_HOURS):
    """Per-exchange price history for `symbol`/`market`, sourced from the
    TickHistory table PersistenceWriter populates. Powers the detail page's
    price chart -- history only exists from whenever the backend started
    sampling, not before."""
    hours = min(hours, MAX_HISTORY_HOURS)
    since = time.time() - hours * 3600
    exchange_list = [e for e in exchanges.split(",") if e]

    stmt = (
        select(TickHistory.exchange, TickHistory.ts, TickHistory.last_price)
        .where(
            TickHistory.norm_symbol == symbol,
            TickHistory.market_type == market,
            TickHistory.ts >= since,
            TickHistory.last_price.is_not(None),
        )
        .order_by(TickHistory.ts)
    )
    if exchange_list:
        stmt = stmt.where(TickHistory.exchange.in_(exchange_list))

    series: dict[str, list[dict]] = {}
    async with async_session() as session:
        result = await session.execute(stmt)
        for exchange, ts, price in result.all():
            series.setdefault(exchange, []).append({"ts": ts, "price": price})

    return {"series": series}
