import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.adapters.registry import build_adapter
from app.api.orderbook_ws import router as orderbook_ws_router
from app.api.rest import router as rest_router
from app.api.ws import broadcast_loop
from app.api.ws import router as ws_router
from app.config import settings
from app.db.base import create_all
from app.db.writer import PersistenceWriter, spread_snapshot_loop
from app.engine.orderbook_hub import OrderBookHub
from app.engine.spread_engine import SpreadEngine
from app.fees import FeeProvider
from app.store.market_store import MarketStore
from app.symbols.discovery import MarketMeta, discover_markets

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    store = MarketStore()
    app.state.market_store = store
    app.state.settings = settings

    await create_all()
    writer = PersistenceWriter(settings)
    app.state.persistence_writer = writer

    adapters = [build_adapter(ex) for ex in settings.enabled_exchanges]
    app.state.adapters = adapters
    # Kept around (keyed by exchange name) so the order-book hub can resolve a
    # symbol's raw_symbol per exchange without re-running discovery -- discarded
    # after adapter startup otherwise, since the ingest tasks only need it once.
    market_metas: dict[str, list[MarketMeta]] = {}
    app.state.market_metas = market_metas

    # Constructed before market_metas is populated -- it only reads the dict
    # (by reference) once a detail page actually subscribes, well after the
    # discovery loop below has filled it in.
    orderbook_hub = OrderBookHub(adapters, market_metas)
    app.state.orderbook_hub = orderbook_hub

    # Seeded from each adapter's published fees; `fee_provider.set(exchange, schedule)`
    # is the hook for a future per-user override or API-key-fetched VIP rate.
    fee_provider = FeeProvider({a.name: a.fees for a in adapters})
    app.state.fee_provider = fee_provider
    spread_engine = SpreadEngine(store, settings, fee_provider)
    app.state.spread_engine = spread_engine

    def on_tick(tick) -> None:
        store.update(tick)
        writer.record_tick(tick)

    tasks: list[asyncio.Task] = []
    for adapter in adapters:
        logger.info("%s: discovering markets", adapter.name)
        markets = await asyncio.to_thread(discover_markets, adapter.name, settings.allowed_quotes)
        logger.info("%s: discovered %d markets", adapter.name, len(markets))
        market_metas[adapter.name] = markets
        await writer.seed_symbols(markets)
        tasks.append(asyncio.create_task(adapter.run(markets, on_tick)))

    tasks.append(asyncio.create_task(broadcast_loop(app)))
    tasks.append(asyncio.create_task(writer.run()))
    tasks.append(asyncio.create_task(writer.prune_loop()))
    tasks.append(
        asyncio.create_task(spread_snapshot_loop(writer, spread_engine, settings.spread_snapshot_interval_seconds))
    )

    yield

    await orderbook_hub.shutdown()
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


app = FastAPI(title="Spreads", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(rest_router)
app.include_router(ws_router)
app.include_router(orderbook_ws_router)
