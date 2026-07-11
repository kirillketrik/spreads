export function formatSymbol(symbol: string): string {
  // strip ccxt's ":SETTLE" suffix off perp symbols, e.g. "LAB/USDT:USDT" -> "LAB/USDT"
  const [pair] = symbol.split(":");
  return pair;
}

export function getQuoteCurrency(symbol: string): string {
  const pair = formatSymbol(symbol);
  return pair.slice(pair.lastIndexOf("/") + 1);
}

export function formatPrice(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "-";
  if (value === 0) return "0";
  const abs = Math.abs(value);
  const digits = abs >= 100 ? 2 : abs >= 1 ? 4 : abs >= 0.01 ? 6 : 8;
  return value.toLocaleString(undefined, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function formatPct(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "-";
  return `${value.toFixed(3)}%`;
}

export function formatSignedPct(value: number): string {
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(3)}%`;
}

export function formatVolume(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "-";
  if (value >= 1_000_000_000) return `$${(value / 1_000_000_000).toFixed(2)}B`;
  if (value >= 1_000_000) return `$${(value / 1_000_000).toFixed(2)}M`;
  if (value >= 1_000) return `$${(value / 1_000).toFixed(1)}K`;
  return `$${value.toFixed(2)}`;
}

export function formatAgo(tsSeconds: number | null | undefined): string {
  if (!tsSeconds) return "-";
  const diffSec = Math.max(0, Date.now() / 1000 - tsSeconds);
  if (diffSec < 60) return `${Math.floor(diffSec)}s`;
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m`;
  return `${Math.floor(diffSec / 3600)}h`;
}

export function formatCountdown(tsMillisOrSeconds: number | null | undefined): string {
  if (!tsMillisOrSeconds) return "-";
  // exchange APIs disagree on units; treat anything past year ~2100-in-seconds as ms
  const tsSeconds = tsMillisOrSeconds > 1e12 ? tsMillisOrSeconds / 1000 : tsMillisOrSeconds;
  const diffSec = tsSeconds - Date.now() / 1000;
  if (diffSec <= 0) return "due";
  const hours = Math.floor(diffSec / 3600);
  const minutes = Math.floor((diffSec % 3600) / 60);
  if (hours > 0) return `${hours}h${minutes}m`;
  return `${minutes}m`;
}

export function formatCountdownClock(tsMillisOrSeconds: number | null | undefined): string {
  if (!tsMillisOrSeconds) return "-";
  // exchange APIs disagree on units; treat anything past year ~2100-in-seconds as ms
  const tsSeconds = tsMillisOrSeconds > 1e12 ? tsMillisOrSeconds / 1000 : tsMillisOrSeconds;
  const diffSec = Math.max(0, tsSeconds - Date.now() / 1000);
  const hours = Math.floor(diffSec / 3600);
  const minutes = Math.floor((diffSec % 3600) / 60);
  const seconds = Math.floor(diffSec % 60);
  const pad = (n: number) => n.toString().padStart(2, "0");
  return `${pad(hours)}:${pad(minutes)}:${pad(seconds)}`;
}
