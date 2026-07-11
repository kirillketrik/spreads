import asyncio
import logging

import orjson
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.models.orderbook import OrderBook
from app.models.tick import MarketType

logger = logging.getLogger(__name__)

router = APIRouter()

QUEUE_MAXSIZE = 200


def _orderbook_to_dict(book: OrderBook) -> dict:
    return {
        "type": "orderbook",
        "exchange": book.exchange,
        "bids": [[p, q] for p, q in book.bids],
        "asks": [[p, q] for p, q in book.asks],
        "ts": book.ts,
    }


@router.websocket("/ws/orderbook")
async def ws_orderbook(websocket: WebSocket, symbol: str, market: str, exchanges: str = "") -> None:
    """Per-connection unicast (unlike /ws/spreads' broadcast): each client only
    gets the exchanges it asked for. Subscribing/unsubscribing through
    OrderBookHub is what actually opens/closes the underlying exchange
    connections -- this endpoint is just the client-facing multiplexer edge."""
    try:
        market_type = MarketType(market)
    except ValueError:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    hub = websocket.app.state.orderbook_hub
    exchange_list = [e for e in exchanges.split(",") if e]

    queue: asyncio.Queue[OrderBook] = asyncio.Queue(maxsize=QUEUE_MAXSIZE)

    def _on_book(book: OrderBook) -> None:
        try:
            queue.put_nowait(book)
        except asyncio.QueueFull:
            pass

    unsubscribes = []
    for exchange in exchange_list:
        unsub = hub.subscribe(exchange, symbol, market_type, _on_book)
        if unsub is not None:
            unsubscribes.append(unsub)
        else:
            logger.info("ws/orderbook: %s doesn't quote %s (%s), skipping", exchange, symbol, market)

    async def _sender() -> None:
        while True:
            book = await queue.get()
            await websocket.send_text(orjson.dumps(_orderbook_to_dict(book)).decode())

    sender_task = asyncio.create_task(_sender())
    try:
        while True:
            # Client sends nothing meaningful; this just parks the handler
            # until disconnect, same pattern as /ws/spreads.
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        sender_task.cancel()
        for unsub in unsubscribes:
            unsub()
