import { useMemo } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { HistoryPoint } from "@/lib/types";
import { formatPrice } from "@/lib/format";

const LINE_COLORS = [
  "#34d399", // emerald-400
  "#60a5fa", // blue-400
  "#f472b6", // pink-400
  "#fbbf24", // amber-400
  "#a78bfa", // violet-400
  "#fb923c", // orange-400
  "#22d3ee", // cyan-400
  "#f87171", // red-400
];

type MergedPoint = { ts: number } & Record<string, number>;

// Recharts plots multiple `<Line>`s off one shared `data` array; each
// exchange samples independently (different throttled tick timestamps), so
// merge into one row per distinct timestamp seen across any exchange, with
// `connectNulls` bridging the gaps where a given exchange has no point yet.
function mergeSeries(series: Record<string, HistoryPoint[]>): MergedPoint[] {
  const byTs = new Map<number, Record<string, number>>();
  for (const [exchange, points] of Object.entries(series)) {
    for (const p of points) {
      const bucket = byTs.get(p.ts) ?? {};
      bucket[exchange] = p.price;
      byTs.set(p.ts, bucket);
    }
  }
  return Array.from(byTs.entries())
    .map(([ts, values]) => ({ ts, ...values }))
    .sort((a, b) => a.ts - b.ts);
}

function formatTime(tsSeconds: number): string {
  return new Date(tsSeconds * 1000).toLocaleTimeString(undefined, {
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function PriceChart({ series }: { series: Record<string, HistoryPoint[]> }) {
  const exchanges = useMemo(() => Object.keys(series).sort(), [series]);
  const data = useMemo(() => mergeSeries(series), [series]);

  if (exchanges.length === 0 || data.length === 0) {
    return (
      <div className="flex h-64 items-center justify-center text-xs text-muted-foreground">
        No price history yet — this builds up as ticks arrive while the app runs.
      </div>
    );
  }

  return (
    <div className="h-64 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 12, left: 4, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
          <XAxis
            dataKey="ts"
            tickFormatter={formatTime}
            stroke="var(--muted-foreground)"
            fontSize={11}
            tickMargin={6}
          />
          <YAxis
            domain={["auto", "auto"]}
            tickFormatter={(v) => formatPrice(v)}
            stroke="var(--muted-foreground)"
            fontSize={11}
            width={80}
          />
          <Tooltip
            labelFormatter={(v) => formatTime(v as number)}
            formatter={(value: number, name: string) => [formatPrice(value), name]}
            contentStyle={{
              backgroundColor: "var(--card)",
              border: "1px solid var(--border)",
              borderRadius: 8,
              fontSize: 12,
            }}
          />
          <Legend wrapperStyle={{ fontSize: 11 }} />
          {exchanges.map((exchange, i) => (
            <Line
              key={exchange}
              type="monotone"
              dataKey={exchange}
              stroke={LINE_COLORS[i % LINE_COLORS.length]}
              strokeWidth={1.5}
              dot={false}
              connectNulls
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
