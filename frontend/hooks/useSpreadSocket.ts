"use client";

import { useEffect, useRef, useState } from "react";
import type { SpreadRow, WsMessage } from "@/lib/types";

const WS_URL =
  process.env.NEXT_PUBLIC_WS_URL ?? "ws://localhost:8000/ws/spreads";

const INITIAL_BACKOFF_MS = 1000;
const MAX_BACKOFF_MS = 15000;

export function useSpreadSocket() {
  const [rows, setRows] = useState<SpreadRow[]>([]);
  const [connected, setConnected] = useState(false);
  const backoffRef = useRef(INITIAL_BACKOFF_MS);
  // Server state, mirrored locally: a snapshot seeds it, each delta patches
  // it in place. Keyed by row id so added/modified/removed are all O(1).
  const rowsMapRef = useRef<Map<string, SpreadRow>>(new Map());
  const lastSeqRef = useRef<number | null>(null);

  useEffect(() => {
    let cancelled = false;
    let ws: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

    function connect() {
      if (cancelled) return;
      ws = new WebSocket(WS_URL);

      ws.onopen = () => {
        setConnected(true);
        backoffRef.current = INITIAL_BACKOFF_MS;
      };

      ws.onmessage = (event) => {
        try {
          const msg: WsMessage = JSON.parse(event.data);
          if (msg.type === "snapshot") {
            rowsMapRef.current = new Map(msg.data.map((r) => [r.id, r]));
            lastSeqRef.current = msg.seq;
            setRows(Array.from(rowsMapRef.current.values()));
          } else if (msg.type === "delta") {
            // A gap (a delta arriving out of sequence -- e.g. a dropped
            // frame) means our held state can no longer be trusted to patch
            // correctly. Force a reconnect rather than silently diverging
            // from the server; the reconnect's initial message is always a
            // full snapshot, so this self-heals without any special
            // "request a snapshot" message type.
            if (lastSeqRef.current !== null && msg.seq !== lastSeqRef.current + 1) {
              ws?.close();
              return;
            }
            lastSeqRef.current = msg.seq;
            for (const row of msg.added) rowsMapRef.current.set(row.id, row);
            for (const row of msg.modified) rowsMapRef.current.set(row.id, row);
            for (const id of msg.removed) rowsMapRef.current.delete(id);
            setRows(Array.from(rowsMapRef.current.values()));
          }
        } catch {
          // ignore malformed frame
        }
      };

      ws.onclose = () => {
        setConnected(false);
        if (cancelled) return;
        reconnectTimer = setTimeout(connect, backoffRef.current);
        backoffRef.current = Math.min(backoffRef.current * 2, MAX_BACKOFF_MS);
      };

      ws.onerror = () => {
        ws?.close();
      };
    }

    connect();

    return () => {
      cancelled = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, []);

  return { rows, connected };
}
