export interface SpreadRange {
  min: number;
  max: number;
}

// grey (zinc-500, min) -> emerald-400 (max)
const GREY: [number, number, number] = [113, 113, 122];
const GREEN: [number, number, number] = [52, 211, 153];

export function computeSpreadRange(
  rows: { netSpreadPct: number; isStale: boolean }[],
  metric: (value: number) => number = (value) => value,
): SpreadRange {
  let min = Infinity;
  let max = -Infinity;
  for (const row of rows) {
    if (row.isStale) continue;
    const value = metric(row.netSpreadPct);
    if (value < min) min = value;
    if (value > max) max = value;
  }
  if (!Number.isFinite(min) || !Number.isFinite(max)) return { min: 0, max: 0 };
  return { min, max };
}

function spreadIntensity(value: number, range: SpreadRange): number {
  if (!Number.isFinite(value)) return 0;
  if (range.max <= range.min) return 1;
  return Math.min(1, Math.max(0, (value - range.min) / (range.max - range.min)));
}

export function spreadTextStyle(value: number, range: SpreadRange): { color: string; fontWeight: number } {
  const t = spreadIntensity(value, range);
  const r = Math.round(GREY[0] + (GREEN[0] - GREY[0]) * t);
  const g = Math.round(GREY[1] + (GREEN[1] - GREY[1]) * t);
  const b = Math.round(GREY[2] + (GREEN[2] - GREY[2]) * t);
  const fontWeight = Math.round((400 + t * 300) / 100) * 100;
  return { color: `rgb(${r} ${g} ${b})`, fontWeight };
}
