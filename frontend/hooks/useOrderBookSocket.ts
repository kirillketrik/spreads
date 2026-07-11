"use client";

import { useEffect, useRef, useState } from "react";
import type { MarketType, OrderBookMessage } from "@/lib/types";

const WS_BASE =
  process.env.NEXT_PUBLIC_WS_URL?.replace(/\/ws\/spreads$/, "") ?? "ws://localhost:8000";

const INITIAL_BACKOFF_MS = 1000;
const MAX_BACKOFF_MS = 15000;

// Unlike useSpreadSocket, /ws/orderbook is a per-connection unicast stream --
// the server only pushes updates for the exchanges this connection asked
// for, keyed by exchange in each frame -- so state here is a map, not a flat
// list, and the connection is torn down and reopened whenever the requested
// symbol/market/exchange selection changes (the query string is the
// subscription).
export function useOrderBookSocket(symbol: string, market: MarketType, exchanges: string[]) {
  const [booksByExchange, setBooksByExchange] = useState<Record<string, OrderBookMessage>>({});
  const [connected, setConnected] = useState(false);
  const backoffRef = useRef(INITIAL_BACKOFF_MS);
  // Stable key so the effect only reconnects when the actual exchange set
  // changes, not on every new-array-identity render.
  const exchangesKey = [...exchanges].sort().join(",");

  useEffect(() => {
    // Callers only mount this hook once they have a non-empty exchange
    // selection for a market section (see MarketSection); nothing to
    // subscribe to otherwise.
    if (!symbol || exchangesKey === "") return;

    let cancelled = false;
    let ws: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

    function connect() {
      if (cancelled) return;
      const params = new URLSearchParams({ symbol, market, exchanges: exchangesKey });
      ws = new WebSocket(`${WS_BASE}/ws/orderbook?${params.toString()}`);

      ws.onopen = () => {
        setConnected(true);
        backoffRef.current = INITIAL_BACKOFF_MS;
      };

      ws.onmessage = (event) => {
        try {
          const msg: OrderBookMessage = JSON.parse(event.data);
          if (msg.type === "orderbook") {
            setBooksByExchange((prev) => ({ ...prev, [msg.exchange]: msg }));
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
  }, [symbol, market, exchangesKey]);

  return { booksByExchange, connected };
}
