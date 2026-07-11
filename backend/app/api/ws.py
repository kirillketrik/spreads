import asyncio
import logging
from typing import Literal, TypedDict

import orjson
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.engine.spread_engine import SpreadEngine

logger = logging.getLogger(__name__)

router = APIRouter()


class SpreadSnapshotMessage(TypedDict):
    type: Literal["snapshot"]
    seq: int
    data: list[dict]


class SpreadDeltaMessage(TypedDict):
    type: Literal["delta"]
    seq: int
    added: list[dict]
    modified: list[dict]
    removed: list[str]


def _dumps(payload: dict) -> str:
    return orjson.dumps(payload).decode()


class ConnectionManager:
    def __init__(self) -> None:
        self.active: set[WebSocket] = set()
        # Canonical "last broadcast" state, shared by every client -- every
        # delta is diffed against this, and it's also exactly what a newly
        # connecting client gets as its snapshot (rather than an independently
        # computed one), so a client's held state and the next delta it
        # receives always agree with each other.
        self.last_rows: dict[str, dict] = {}
        self.seq = 0

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.active.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.active.discard(ws)

    def snapshot_message(self) -> SpreadSnapshotMessage:
        return {"type": "snapshot", "seq": self.seq, "data": list(self.last_rows.values())}

    async def broadcast_delta(self, rows: dict[str, dict]) -> None:
        added: list[dict] = []
        modified: list[dict] = []
        for row_id, row in rows.items():
            prev = self.last_rows.get(row_id)
            if prev is None:
                added.append(row)
            elif prev != row:
                modified.append(row)
        removed = [row_id for row_id in self.last_rows if row_id not in rows]

        self.last_rows = rows
        if not (added or modified or removed):
            # Nothing changed since the last tick -- skip the broadcast
            # entirely rather than sending an empty delta to every client.
            return

        self.seq += 1
        message: SpreadDeltaMessage = {
            "type": "delta",
            "seq": self.seq,
            "added": added,
            "modified": modified,
            "removed": removed,
        }
        await self._send_all(_dumps(message))

    async def _send_all(self, text: str) -> None:
        # Serialized once by the caller, fanned out to every connection --
        # avoids re-encoding the same payload once per client.
        dead: list[WebSocket] = []
        for ws in self.active:
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


manager = ConnectionManager()


@router.websocket("/ws/spreads")
async def ws_spreads(websocket: WebSocket) -> None:
    await manager.connect(websocket)
    try:
        await websocket.send_text(_dumps(manager.snapshot_message()))
        while True:
            # Keep the connection alive / drain any client pings; server pushes are
            # driven by the broadcast loop task, not by client messages.
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)


def row_to_dict(row) -> dict:
    return {
        "id": row.id,
        "kind": row.kind.value,
        "symbol": row.symbol,
        "exchangeA": row.exchange_a,
        "marketA": row.market_a.value,
        "priceA": row.price_a,
        "exchangeB": row.exchange_b,
        "marketB": row.market_b.value if row.market_b else None,
        "priceB": row.price_b,
        "markPriceA": row.mark_price_a,
        "markPriceB": row.mark_price_b,
        "bidA": row.bid_a,
        "askA": row.ask_a,
        "bidB": row.bid_b,
        "askB": row.ask_b,
        "volumeA": row.volume_a,
        "volumeB": row.volume_b,
        "spreadAbs": row.spread_abs,
        "spreadPct": row.spread_pct,
        "feePct": row.fee_pct,
        "netSpreadPct": row.net_spread_pct,
        "fundingDiffPct": row.funding_diff_pct,
        "fundingRateA": row.funding_rate_a,
        "fundingRateB": row.funding_rate_b,
        "nextFundingTimeA": row.next_funding_time_a,
        "nextFundingTimeB": row.next_funding_time_b,
        "isStale": row.is_stale,
        "exchangeCount": row.exchange_count,
        "ts": row.ts,
    }


async def broadcast_loop(app) -> None:
    engine: SpreadEngine = app.state.spread_engine
    interval = app.state.settings.broadcast_interval_seconds
    while True:
        try:
            rows = {r.id: row_to_dict(r) for r in engine.compute_all()}
            if manager.active:
                await manager.broadcast_delta(rows)
            else:
                # No one's listening -- still track the latest state so the
                # next connecting client gets a snapshot without waiting for
                # the following tick.
                manager.last_rows = rows
        except Exception:
            logger.exception("broadcast_loop error")
        await asyncio.sleep(interval)
