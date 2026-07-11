"use client";

import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useSymbolExchanges } from "@/hooks/useSymbolExchanges";
import { ExchangeSelector, exchangeKey } from "@/components/SpreadDetail/ExchangeSelector";
import { MarketSection } from "@/components/SpreadDetail/MarketSection";
import type { OrderBookUnit } from "@/components/SpreadDetail/OrderBookPanel";
import { formatSymbol } from "@/lib/format";
import type { MarketType, SymbolExchangeInfo } from "@/lib/types";

const ORDER_BOOK_UNITS: { value: OrderBookUnit; label: string }[] = [
  { value: "token", label: "Token" },
  { value: "usdt", label: "USDT" },
];

function OrderBookUnitToggle({
  unit,
  onChange,
}: {
  unit: OrderBookUnit;
  onChange: (unit: OrderBookUnit) => void;
}) {
  return (
    <div className="flex gap-1">
      {ORDER_BOOK_UNITS.map((opt) => (
        <button
          key={opt.value}
          type="button"
          onClick={() => onChange(opt.value)}
          className={`rounded-full border px-2 py-0.5 text-[11px] ${
            unit === opt.value
              ? "border-emerald-700 bg-emerald-950 text-emerald-300"
              : "border-border text-muted-foreground hover:border-emerald-700 hover:text-emerald-300"
          }`}
        >
          {opt.label}
        </button>
      ))}
    </div>
  );
}

function groupByMarket(exchanges: SymbolExchangeInfo[], selected: Set<string>) {
  const map: Partial<Record<MarketType, SymbolExchangeInfo[]>> = {};
  for (const e of exchanges) {
    if (!selected.has(exchangeKey(e.exchange, e.market))) continue;
    (map[e.market] ??= []).push(e);
  }
  return map;
}

function SpreadDetailContent() {
  const params = useParams<{ symbol: string }>();
  const symbol = decodeURIComponent(params.symbol);
  const searchParams = useSearchParams();
  const marketHint = (searchParams.get("market") as MarketType) ?? "spot";
  const aHint = searchParams.get("a");
  const bHint = searchParams.get("b");

  const exchanges = useSymbolExchanges(symbol);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [orderBookUnit, setOrderBookUnit] = useState<OrderBookUnit>("token");
  const initializedRef = useRef(false);

  useEffect(() => {
    if (initializedRef.current || exchanges.length === 0) return;
    initializedRef.current = true;
    const hints = [aHint, bHint].filter((x): x is string => !!x);
    const all = new Set(exchanges.map((e) => exchangeKey(e.exchange, e.market)));
    const hinted = new Set(
      exchanges
        .filter((e) => hints.includes(e.exchange) && e.market === marketHint)
        .map((e) => exchangeKey(e.exchange, e.market)),
    );
    // Default selection, computed once the exchange list first loads: the
    // referring row's exchanges if the query hints matched anything real,
    // else every exchange currently quoting this symbol.
    setSelected(hinted.size > 0 ? hinted : all);
  }, [exchanges, aHint, bHint, marketHint]);

  const byMarket = useMemo(() => groupByMarket(exchanges, selected), [exchanges, selected]);
  const marketsWithSelection = (Object.keys(byMarket) as MarketType[]).filter(
    (m) => (byMarket[m]?.length ?? 0) > 0,
  );

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-4 p-6">
      <header className="flex items-center justify-between">
        <div>
          <Link href="/" className="text-xs text-muted-foreground hover:text-foreground hover:underline">
            &larr; Back to scanner
          </Link>
          <h1 className="mt-1 font-mono text-lg font-semibold text-foreground">{formatSymbol(symbol)}</h1>
        </div>
      </header>

      <div className="flex flex-col gap-2">
        <h2 className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Exchanges</h2>
        <ExchangeSelector exchanges={exchanges} selected={selected} onChange={setSelected} />
      </div>

      <div className="flex flex-col gap-2">
        <h2 className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Order book unit</h2>
        <OrderBookUnitToggle unit={orderBookUnit} onChange={setOrderBookUnit} />
      </div>

      {marketsWithSelection.length === 0 ? (
        <p className="py-12 text-center text-sm text-muted-foreground">
          Select at least one exchange above to see its chart and order book.
        </p>
      ) : (
        marketsWithSelection.map((market) => (
          <MarketSection
            key={market}
            symbol={symbol}
            market={market}
            entries={byMarket[market]!}
            orderBookUnit={orderBookUnit}
          />
        ))
      )}
    </div>
  );
}

export default function SpreadDetailPage() {
  // useSearchParams requires a Suspense boundary in production builds
  // (Next.js CSR-bailout rule), even though this route is always
  // dynamically rendered in practice.
  return (
    <Suspense fallback={<div className="p-6 text-sm text-muted-foreground">Loading…</div>}>
      <SpreadDetailContent />
    </Suspense>
  );
}
