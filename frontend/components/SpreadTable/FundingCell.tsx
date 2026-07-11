import { formatCountdownClock } from "@/lib/format";
import { ExchangeIcon } from "@/components/ExchangeIcon";

export function fundingColor(rate: number): string {
  if (rate > 0) return "text-emerald-400";
  if (rate < 0) return "text-red-400";
  return "text-muted-foreground";
}

// Standard "funding rate for one exchange" cell: icon, rate, countdown to the
// next funding time. Used by the Futures, Fair Price and Funding tabs.
export function FundingCell({
  exchange,
  rate,
  nextFundingTime,
}: {
  exchange: string;
  rate: number | null;
  nextFundingTime: number | null;
}) {
  return (
    <div className="flex items-center gap-1">
      <ExchangeIcon exchange={exchange} />
      {rate == null ? (
        <span className="font-mono text-xs text-muted-foreground">-</span>
      ) : (
        <div className="font-mono text-xs">
          <div className={fundingColor(rate)}>{(rate * 100).toFixed(4)}%</div>
          <div className="text-[11px] text-muted-foreground">{formatCountdownClock(nextFundingTime)}</div>
        </div>
      )}
    </div>
  );
}
