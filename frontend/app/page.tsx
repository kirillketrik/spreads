"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { StatCards } from "@/components/StatCards";
import { TabSwitcher, TABS } from "@/components/TabSwitcher";
import { FilterBar, DEFAULT_FILTERS, type ExchangeMode, type Filters } from "@/components/FilterBar";
import { SpreadTable, type SpreadColumns } from "@/components/SpreadTable/SpreadTable";
import { fairPriceColumns } from "@/components/SpreadTable/fairPriceColumns";
import { fundingColumns } from "@/components/SpreadTable/fundingColumns";
import { futuresColumns } from "@/components/SpreadTable/futuresColumns";
import { spotColumns } from "@/components/SpreadTable/spotColumns";
import { ExchangeStatusBadge } from "@/components/ExchangeStatus/ExchangeStatusBadge";
import { useSpreadSocket } from "@/hooks/useSpreadSocket";
import { useExchangeStatus } from "@/hooks/useExchangeStatus";
import { useStickToBottom } from "@/hooks/useStickToBottom";
import { getQuoteCurrency } from "@/lib/format";
import type { SpreadKind, SpreadRow } from "@/lib/types";

const COLUMNS_BY_TAB: Partial<Record<SpreadKind, SpreadColumns>> = {
  basis: fairPriceColumns,
  "perp-perp": futuresColumns,
  "spot-spot": spotColumns,
  funding: fundingColumns,
};

const FILTERS_STORAGE_KEY = "spreads.filtersByKind";

function parseFilters(parsed: unknown): Filters {
  const p = (parsed ?? {}) as Partial<Record<keyof Filters, unknown>>;
  return {
    minSpreadPct: (p.minSpreadPct as number | null) ?? null,
    maxSpreadPct: (p.maxSpreadPct as number | null) ?? null,
    minVolume: (p.minVolume as number | null) ?? null,
    maxVolume: (p.maxVolume as number | null) ?? null,
    minExchangeCount: (p.minExchangeCount as number | null) ?? null,
    exchangeModes: new Map(Array.isArray(p.exchangeModes) ? (p.exchangeModes as [string, ExchangeMode][]) : []),
    quotes: new Set(Array.isArray(p.quotes) ? (p.quotes as string[]) : []),
  };
}

function defaultFiltersByKind(): Record<SpreadKind, Filters> {
  return Object.fromEntries(TABS.map((t) => [t.kind, DEFAULT_FILTERS])) as Record<SpreadKind, Filters>;
}

// Each tab keeps its own independent set of filters (e.g. a volume floor
// set on the Futures tab shouldn't hide rows on the Spot tab). Reads
// localStorage, so this must only ever run client-side, post-mount -- never
// as a useState initializer, since that also runs during SSR's hydration
// pass and would diverge from the server-rendered (localStorage-less) HTML.
// React does not patch most attribute mismatches from a hydration diff
// (e.g. a stuck `disabled` on the Clear filters button), so seeding this
// synchronously silently breaks the button instead of throwing.
function loadFiltersByKind(): Record<SpreadKind, Filters> {
  const defaults = defaultFiltersByKind();
  try {
    const raw = window.localStorage.getItem(FILTERS_STORAGE_KEY);
    if (!raw) return defaults;
    const parsed = JSON.parse(raw);
    for (const tab of TABS) {
      if (parsed[tab.kind]) defaults[tab.kind] = parseFilters(parsed[tab.kind]);
    }
    return defaults;
  } catch {
    return defaults;
  }
}

function serializeFiltersByKind(filtersByKind: Record<SpreadKind, Filters>): string {
  const out: Partial<Record<SpreadKind, unknown>> = {};
  for (const [kind, filters] of Object.entries(filtersByKind) as [SpreadKind, Filters][]) {
    out[kind] = {
      ...filters,
      exchangeModes: Array.from(filters.exchangeModes.entries()),
      quotes: Array.from(filters.quotes),
    };
  }
  return JSON.stringify(out);
}

function matchesExchangeFilter(r: SpreadRow, filters: Filters): boolean {
  const legs = [r.exchangeA, r.exchangeB].filter((e): e is string => e != null);
  if (legs.some((leg) => filters.exchangeModes.get(leg) === "exclude")) return false;
  const hasIncludeFilter = [...filters.exchangeModes.values()].includes("include");
  if (hasIncludeFilter && !legs.some((leg) => filters.exchangeModes.get(leg) === "include")) return false;
  return true;
}

function passesFilters(r: SpreadRow, filters: Filters): boolean {
  if (filters.minSpreadPct != null && r.netSpreadPct < filters.minSpreadPct) return false;
  if (filters.maxSpreadPct != null && r.netSpreadPct > filters.maxSpreadPct) return false;
  const vol = r.volumeA ?? 0;
  if (filters.minVolume != null && vol < filters.minVolume) return false;
  if (filters.maxVolume != null && vol > filters.maxVolume) return false;
  if (filters.minExchangeCount != null && r.exchangeCount < filters.minExchangeCount) return false;
  if (filters.quotes.size > 0 && !filters.quotes.has(getQuoteCurrency(r.symbol))) return false;
  return matchesExchangeFilter(r, filters);
}

// Higher is better for every kind except basis, which is signed -- only the
// magnitude of the deviation matters for ranking, not its direction.
function rankValue(r: SpreadRow): number {
  return r.kind === "basis" ? Math.abs(r.netSpreadPct) : r.netSpreadPct;
}

export default function Home() {
  const { rows, connected } = useSpreadSocket();
  const exchangeStatuses = useExchangeStatus();
  const [activeTab, setActiveTab] = useState<SpreadKind>("perp-perp");
  const [filtersByKind, setFiltersByKind] = useState<Record<SpreadKind, Filters>>(defaultFiltersByKind);
  const filters = filtersByKind[activeTab];
  const skipNextPersist = useRef(true);

  useEffect(() => {
    // Deliberately deferred to after mount instead of loaded synchronously
    // in useState -- localStorage isn't available during SSR, so seeding
    // state with it up front would make the client's hydration-time render
    // disagree with the server-rendered HTML. React doesn't patch most
    // hydration attribute mismatches (e.g. the Clear filters button's
    // `disabled`), so that used to leave it permanently stuck.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setFiltersByKind(loadFiltersByKind());
  }, []);

  useEffect(() => {
    // The mount-time render always starts from defaults (see above), so its
    // persist pass would clobber localStorage before the load effect's
    // setFiltersByKind takes effect. Skip that one write; every write after
    // reflects real (possibly user-driven) state.
    if (skipNextPersist.current) {
      skipNextPersist.current = false;
      return;
    }
    localStorage.setItem(FILTERS_STORAGE_KEY, serializeFiltersByKind(filtersByKind));
  }, [filtersByKind]);

  function setFilters(next: Filters) {
    setFiltersByKind((prev) => ({ ...prev, [activeTab]: next }));
  }

  const allExchanges = useMemo(() => {
    const set = new Set<string>();
    rows.forEach((r) => {
      set.add(r.exchangeA);
      if (r.exchangeB) set.add(r.exchangeB);
    });
    return Array.from(set).sort();
  }, [rows]);

  const allQuotes = useMemo(() => {
    const set = new Set<string>();
    rows.forEach((r) => set.add(getQuoteCurrency(r.symbol)));
    return Array.from(set).sort();
  }, [rows]);

  const countsByKind = useMemo(() => {
    const counts: Record<SpreadKind, number> = {
      "spot-spot": 0,
      "perp-perp": 0,
      "perp-spot": 0,
      basis: 0,
      funding: 0,
    };
    rows.forEach((r) => counts[r.kind]++);
    return counts;
  }, [rows]);

  const filteredRows = useMemo(() => {
    // Multiple exchange pairs can produce a spread for the same symbol; show
    // only the best one per symbol, falling back to the next-best that still
    // matches the active filters if the top one doesn't (e.g. an excluded
    // exchange).
    const bySymbol = new Map<string, SpreadRow[]>();
    for (const r of rows) {
      if (r.kind !== activeTab) continue;
      const group = bySymbol.get(r.symbol);
      if (group) group.push(r);
      else bySymbol.set(r.symbol, [r]);
    }
    const best: SpreadRow[] = [];
    for (const group of bySymbol.values()) {
      const sorted = [...group].sort((a, b) => rankValue(b) - rankValue(a));
      const match = sorted.find((r) => passesFilters(r, filters));
      if (match) best.push(match);
    }
    return best;
  }, [rows, activeTab, filters]);

  useStickToBottom(filteredRows);

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-4 p-6">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-lg font-semibold text-foreground">Active Spreads</h1>
          <p className="text-xs text-muted-foreground">
            Local CEX spread scanner &middot;{" "}
            <span className={connected ? "text-emerald-400" : "text-red-500"}>
              {connected ? "Live" : "Disconnected"}
            </span>
          </p>
        </div>
        <div className="flex gap-2">
          {exchangeStatuses.map((h) => (
            <ExchangeStatusBadge key={h.exchange} health={h} />
          ))}
        </div>
      </header>

      <StatCards rows={filteredRows} />

      <TabSwitcher active={activeTab} counts={countsByKind} onChange={setActiveTab} />

      <FilterBar filters={filters} onChange={setFilters} allExchanges={allExchanges} allQuotes={allQuotes} />

      <SpreadTable data={filteredRows} columns={COLUMNS_BY_TAB[activeTab]} />
    </div>
  );
}
