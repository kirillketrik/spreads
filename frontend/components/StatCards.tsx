import type { SpreadRow } from "@/lib/types";
import { Card, CardContent } from "@/components/ui/card";

function StatCard({ label, value }: { label: string; value: string }) {
  return (
    <Card className="flex-1">
      <CardContent>
        <div className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
          {label}
        </div>
        <div className="mt-1 font-mono text-xl font-semibold text-foreground">{value}</div>
      </CardContent>
    </Card>
  );
}

export function StatCards({ rows }: { rows: SpreadRow[] }) {
  const active = rows.length;
  const avgSpread = active
    ? rows.reduce((sum, r) => sum + r.netSpreadPct, 0) / active
    : 0;
  const maxSpread = active ? Math.max(...rows.map((r) => r.netSpreadPct)) : 0;
  const arbWindows = rows.filter((r) => r.netSpreadPct >= 2).length;

  return (
    <div className="flex flex-wrap gap-3">
      <StatCard label="Active Spreads" value={active.toString()} />
      <StatCard label="Avg. Spread (after fees)" value={`${avgSpread.toFixed(2)}%`} />
      <StatCard label="Max Spread (after fees)" value={`${maxSpread.toFixed(2)}%`} />
      <StatCard label="Arb Windows (>2%)" value={arbWindows.toString()} />
    </div>
  );
}
