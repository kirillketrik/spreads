"use client";

import { useEffect, useState } from "react";
import type { ExchangeHealth } from "@/lib/types";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const POLL_INTERVAL_MS = 5000;

export function useExchangeStatus() {
  const [statuses, setStatuses] = useState<ExchangeHealth[]>([]);

  useEffect(() => {
    let cancelled = false;

    async function poll() {
      try {
        const res = await fetch(`${API_URL}/api/exchanges/status`);
        const data = await res.json();
        if (!cancelled) setStatuses(data.exchanges);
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
  }, []);

  return statuses;
}
