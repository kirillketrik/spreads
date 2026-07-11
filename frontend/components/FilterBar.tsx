"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ExchangeIcon } from "@/components/ExchangeIcon";

// Absence from the map means "normal" (no opinion on this exchange). Each
// chip cycles normal -> include -> exclude -> normal on click.
export type ExchangeMode = "include" | "exclude";

export interface Filters {
  minSpreadPct: number | null;
  maxSpreadPct: number | null;
  minVolume: number | null;
  maxVolume: number | null;
  minExchangeCount: number | null;
  exchangeModes: Map<string, ExchangeMode>;
  // Empty set means "no opinion" (show every quote currency); a non-empty
  // set means "show only these", mirroring exchangeModes' include semantics.
  quotes: Set<string>;
}

export const DEFAULT_FILTERS: Filters = {
  minSpreadPct: null,
  maxSpreadPct: null,
  minVolume: null,
  maxVolume: null,
  minExchangeCount: null,
  exchangeModes: new Map(),
  quotes: new Set(),
};

function hasActiveFilters(filters: Filters): boolean {
  return (
    filters.minSpreadPct != null ||
    filters.maxSpreadPct != null ||
    filters.minVolume != null ||
    filters.maxVolume != null ||
    filters.minExchangeCount != null ||
    filters.exchangeModes.size > 0 ||
    filters.quotes.size > 0
  );
}

const SPREAD_PRESETS = [1, 2, 5, 10];
const VOLUME_PRESETS: { label: string; value: number }[] = [
  { label: "50K", value: 50_000 },
  { label: "500K", value: 500_000 },
  { label: "1M", value: 1_000_000 },
  { label: "5M", value: 5_000_000 },
];
const MIN_EXCHANGE_PRESETS = [3, 5, 7, 10];

function PresetButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`rounded-full border px-2 py-0.5 text-[11px] ${
        active
          ? "border-emerald-700 bg-emerald-950 text-emerald-300"
          : "border-border text-muted-foreground hover:border-emerald-700 hover:text-emerald-300"
      }`}
    >
      {children}
    </button>
  );
}

// Mirrors MIN_PLAUSIBLE_SPREAD_PCT / MAX_PLAUSIBLE_SPREAD_PCT in
// backend/app/engine/spread_engine.py -- the backend already drops rows
// outside this range, so letting the filter go further is a no-op.
const MIN_SPREAD_PCT = 0.01;
const MAX_SPREAD_PCT = 1000;

function parseOptionalNumber(raw: string): number | null {
  if (raw === "") return null;
  const value = Number(raw);
  return Number.isNaN(value) ? null : value;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), max);
}

const SUFFIX_EXPONENTS: Record<string, number> = { k: 3, m: 6, b: 9 };

// Accepts shorthand like "20k" (20,000), "20m" (20,000,000), "20b"
// (20,000,000,000). Each trailing letter multiplies by its own power of
// ten -- "kk" is 10^3 * 10^3 = 10^6, same as "m" -- so any run of k/m/b
// works, not just single letters. Suffixes are case-insensitive but must
// be Latin letters -- these are literal ASCII "k"/"m"/"b" in the pattern,
// so a visually-identical Cyrillic "к"/"м"/"б" simply won't match and the
// input is rejected.
function parseVolumeInput(raw: string): number | null {
  const trimmed = raw.trim();
  if (trimmed === "") return null;
  const match = /^(\d+(?:\.\d+)?)([kmb]+)?$/i.exec(trimmed);
  if (!match) return null;
  const [, numPart, suffix] = match;
  let exponent = 0;
  if (suffix) {
    for (const letter of suffix.toLowerCase()) exponent += SUFFIX_EXPONENTS[letter];
  }
  return Number(numPart) * 10 ** exponent;
}

export function FilterBar({
  filters,
  onChange,
  allExchanges,
  allQuotes,
}: {
  filters: Filters;
  onChange: (next: Filters) => void;
  allExchanges: string[];
  allQuotes: string[];
}) {
  const [minVolumeText, setMinVolumeText] = useState(filters.minVolume?.toString() ?? "");
  const [maxVolumeText, setMaxVolumeText] = useState(filters.maxVolume?.toString() ?? "");

  function clearFilters() {
    setMinVolumeText("");
    setMaxVolumeText("");
    onChange(DEFAULT_FILTERS);
  }

  function cycleExchangeMode(ex: string) {
    const next = new Map(filters.exchangeModes);
    const current = next.get(ex);
    if (current === undefined) next.set(ex, "include");
    else if (current === "include") next.set(ex, "exclude");
    else next.delete(ex);
    onChange({ ...filters, exchangeModes: next });
  }

  function toggleQuote(quote: string) {
    const next = new Set(filters.quotes);
    if (next.has(quote)) next.delete(quote);
    else next.add(quote);
    onChange({ ...filters, quotes: next });
  }

  function commitMinSpread(value: number): number {
    let v = clamp(value, MIN_SPREAD_PCT, MAX_SPREAD_PCT);
    if (filters.maxSpreadPct != null && v > filters.maxSpreadPct) v = filters.maxSpreadPct;
    onChange({ ...filters, minSpreadPct: v });
    return v;
  }

  function updateMinSpread(raw: string) {
    const value = parseOptionalNumber(raw);
    if (value == null) {
      onChange({ ...filters, minSpreadPct: null });
      return;
    }
    commitMinSpread(value);
  }

  function applySpreadPreset(value: number) {
    if (filters.minSpreadPct === value) {
      onChange({ ...filters, minSpreadPct: null });
      return;
    }
    commitMinSpread(value);
  }

  function updateMaxSpread(raw: string) {
    let value = parseOptionalNumber(raw);
    if (value != null) {
      value = clamp(value, MIN_SPREAD_PCT, MAX_SPREAD_PCT);
      if (filters.minSpreadPct != null && value < filters.minSpreadPct) value = filters.minSpreadPct;
    }
    onChange({ ...filters, maxSpreadPct: value });
  }

  function commitMinVolume(value: number): number {
    let v = Math.max(value, 0);
    if (filters.maxVolume != null && v > filters.maxVolume) v = filters.maxVolume;
    onChange({ ...filters, minVolume: v });
    return v;
  }

  function updateMinVolume(raw: string) {
    setMinVolumeText(raw);
    if (raw.trim() === "") {
      onChange({ ...filters, minVolume: null });
      return;
    }
    const value = parseVolumeInput(raw);
    if (value == null) return; // unparsable so far (e.g. still mid-typing) -- leave the committed filter alone
    const committed = commitMinVolume(value);
    if (committed !== value) setMinVolumeText(committed.toString());
  }

  function applyVolumePreset(value: number) {
    if (filters.minVolume === value) {
      setMinVolumeText("");
      onChange({ ...filters, minVolume: null });
      return;
    }
    const committed = commitMinVolume(value);
    setMinVolumeText(committed.toString());
  }

  function updateMinExchangeCount(raw: string) {
    const value = parseOptionalNumber(raw);
    onChange({ ...filters, minExchangeCount: value != null ? Math.max(Math.trunc(value), 1) : null });
  }

  function updateMaxVolume(raw: string) {
    setMaxVolumeText(raw);
    if (raw.trim() === "") {
      onChange({ ...filters, maxVolume: null });
      return;
    }
    let value = parseVolumeInput(raw);
    if (value == null) return;
    if (filters.minVolume != null && value < filters.minVolume) {
      value = filters.minVolume;
      setMaxVolumeText(value.toString());
    }
    onChange({ ...filters, maxVolume: value });
  }

  return (
    <Card>
      <CardContent className="flex flex-col gap-3">
        <div className="flex flex-wrap items-start justify-between gap-6">
          <div className="flex flex-wrap gap-6">
            <div className="flex flex-col items-start gap-1 text-xs font-normal text-muted-foreground">
              Spread % (after fees)
              <div className="flex items-center gap-1.5">
                <Input
                  type="number"
                  step="0.01"
                  min={MIN_SPREAD_PCT}
                  max={MAX_SPREAD_PCT}
                  placeholder="min"
                  value={filters.minSpreadPct ?? ""}
                  onChange={(e) => updateMinSpread(e.target.value)}
                  className="w-24 font-mono"
                />
                <span>&ndash;</span>
                <Input
                  type="number"
                  step="0.01"
                  min={MIN_SPREAD_PCT}
                  max={MAX_SPREAD_PCT}
                  placeholder="max"
                  value={filters.maxSpreadPct ?? ""}
                  onChange={(e) => updateMaxSpread(e.target.value)}
                  className="w-24 font-mono"
                />
              </div>
              <div className="flex gap-1">
                {SPREAD_PRESETS.map((preset) => (
                  <PresetButton
                    key={preset}
                    active={filters.minSpreadPct === preset}
                    onClick={() => applySpreadPreset(preset)}
                  >
                    &ge;{preset}%
                  </PresetButton>
                ))}
              </div>
            </div>
            <div className="flex flex-col items-start gap-1 text-xs font-normal text-muted-foreground">
              Volume (USD) &middot; e.g. 20k, 20m, 20b
              <div className="flex items-center gap-1.5">
                <Input
                  type="text"
                  inputMode="text"
                  placeholder="min"
                  value={minVolumeText}
                  aria-invalid={minVolumeText.trim() !== "" && parseVolumeInput(minVolumeText) == null}
                  onChange={(e) => updateMinVolume(e.target.value)}
                  className="w-28 font-mono"
                />
                <span>&ndash;</span>
                <Input
                  type="text"
                  inputMode="text"
                  placeholder="max"
                  value={maxVolumeText}
                  aria-invalid={maxVolumeText.trim() !== "" && parseVolumeInput(maxVolumeText) == null}
                  onChange={(e) => updateMaxVolume(e.target.value)}
                  className="w-28 font-mono"
                />
              </div>
              <div className="flex gap-1">
                {VOLUME_PRESETS.map((preset) => (
                  <PresetButton
                    key={preset.value}
                    active={filters.minVolume === preset.value}
                    onClick={() => applyVolumePreset(preset.value)}
                  >
                    &ge;{preset.label}
                  </PresetButton>
                ))}
              </div>
            </div>
            <div className="flex flex-col items-start gap-1 text-xs font-normal text-muted-foreground">
              Min Exchanges
              <Input
                type="number"
                step="1"
                min={1}
                placeholder="min"
                value={filters.minExchangeCount ?? ""}
                onChange={(e) => updateMinExchangeCount(e.target.value)}
                className="w-20 font-mono"
              />
              <div className="flex gap-1">
                {MIN_EXCHANGE_PRESETS.map((preset) => (
                  <PresetButton
                    key={preset}
                    active={filters.minExchangeCount === preset}
                    onClick={() =>
                      onChange({
                        ...filters,
                        minExchangeCount: filters.minExchangeCount === preset ? null : preset,
                      })
                    }
                  >
                    &ge;{preset}
                  </PresetButton>
                ))}
              </div>
            </div>
          </div>
          <Button variant="outline" size="sm" disabled={!hasActiveFilters(filters)} onClick={clearFilters}>
            Clear filters
          </Button>
        </div>
        {allQuotes.length > 0 && (
          <div>
            <div className="mb-1.5 text-xs text-muted-foreground">Quote currency</div>
            <div className="flex flex-wrap gap-1.5">
              {allQuotes.map((quote) => (
                <button
                  key={quote}
                  type="button"
                  onClick={() => toggleQuote(quote)}
                  aria-pressed={filters.quotes.has(quote)}
                  className={`rounded-full border px-2.5 py-1 text-xs uppercase ${
                    filters.quotes.has(quote)
                      ? "border-emerald-700 bg-emerald-950 text-emerald-300"
                      : "border-border bg-transparent text-muted-foreground"
                  }`}
                >
                  {quote}
                </button>
              ))}
            </div>
          </div>
        )}
        <div>
          <div className="mb-1.5 text-xs text-muted-foreground">
            Exchanges &middot; click to require, click again to exclude
          </div>
          <div className="flex flex-wrap gap-1.5">
            {allExchanges.map((ex) => {
              const mode = filters.exchangeModes.get(ex);
              const modeClass =
                mode === "include"
                  ? "border-emerald-700 bg-emerald-950 text-emerald-300 hover:bg-emerald-950 hover:text-emerald-300"
                  : mode === "exclude"
                    ? "border-red-700 bg-red-950 text-red-300 hover:bg-red-950 hover:text-red-300"
                    : "border-border bg-transparent text-muted-foreground";
              return (
                <button
                  key={ex}
                  type="button"
                  onClick={() => cycleExchangeMode(ex)}
                  aria-label={`${ex}: ${mode ?? "normal"} (click to change)`}
                  className={`flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs uppercase ${modeClass}`}
                >
                  <ExchangeIcon exchange={ex} />
                  {ex}
                  {mode === "include" && <span aria-hidden>+</span>}
                  {mode === "exclude" && <span aria-hidden>&minus;</span>}
                </button>
              );
            })}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
