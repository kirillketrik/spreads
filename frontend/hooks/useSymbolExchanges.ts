"use client";

import { useEffect, useState } from "react";
import type { SymbolExchangeInfo } from "@/lib/types";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const POLL_INTERVAL_MS = 5000;

export function useSymbolExchanges(symbol: string) {
  const [exchanges, setExchanges] = useState<SymbolExchangeInfo[]>([]);

  useEffect(() => {
    if (!symbol) return;
    let cancelled = false;

    async function poll() {
      try {
        const res = await fetch(`${API_URL}/api/symbols/${encodeURIComponent(symbol)}/exchanges`);
        if (!res.ok) return;
        const data = await res.json();
        if (!cancelled) setExchanges(data.exchanges ?? []);
      } catch {
        // backend not reachable yet; keep last known state
      }
    }

    poll();
    const id = setInterval(poll, POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [symbol]);

  return exchanges;
}
