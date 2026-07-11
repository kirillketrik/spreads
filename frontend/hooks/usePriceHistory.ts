"use client";

import { useEffect, useState } from "react";
import type { HistoryResponse, MarketType } from "@/lib/types";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const REFRESH_INTERVAL_MS = 30000;

export function usePriceHistory(symbol: string, market: MarketType, exchanges: string[], hours = 6) {
  const [series, setSeries] = useState<Record<string, { ts: number; price: number }[]>>({});
  const exchangesKey = [...exchanges].sort().join(",");

  useEffect(() => {
    // Callers only mount this hook once they have a non-empty exchange
    // selection for a market section (see MarketSection); nothing to fetch
    // otherwise.
    if (!symbol || exchangesKey === "") return;

    let cancelled = false;

    async function load() {
      try {
        const params = new URLSearchParams({
          symbol,
          market,
          exchanges: exchangesKey,
          hours: String(hours),
        });
        const res = await fetch(`${API_URL}/api/history?${params.toString()}`);
        if (!res.ok) return;
        const data: HistoryResponse = await res.json();
        if (!cancelled) setSeries(data.series ?? {});
      } catch {
        // backend not reachable / endpoint not up yet; keep last known state
      }
    }

    load();
    const id = setInterval(load, REFRESH_INTERVAL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [symbol, market, exchangesKey, hours]);

  return series;
}
