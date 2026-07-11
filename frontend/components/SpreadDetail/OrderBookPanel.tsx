import { useMemo } from "react";
import type { OrderBookLevel, OrderBookMessage } from "@/lib/types";
import { formatPrice, formatVolume } from "@/lib/format";
import { ExchangeIcon } from "@/components/ExchangeIcon";
import { Card, CardContent } from "@/components/ui/card";

export type OrderBookUnit = "token" | "usdt";

const MAX_LEVELS = 12;

// Depth-bar width and the displayed number both key off this -- in "usdt"
// mode a level's weight is its notional (price * qty), not its raw token
// qty, so a $1M level reads as bigger than a $10 one even if the token qty
// says otherwise.
function displayValue(level: OrderBookLevel, unit: OrderBookUnit): number {
  const [price, qty] = level;
  return unit === "usdt" ? price * qty : qty;
}

function Row({
  level,
  maxValue,
  unit,
  side,
}: {
  level: OrderBookLevel;
  maxValue: number;
  unit: OrderBookUnit;
  side: "bid" | "ask";
}) {
  const [price] = level;
  const value = displayValue(level, unit);
  const widthPct = maxValue > 0 ? Math.min(100, (value / maxValue) * 100) : 0;
  const barColor = side === "bid" ? "bg-emerald-400/15" : "bg-red-400/15";
  const textColor = side === "bid" ? "text-emerald-400" : "text-red-400";
  return (
    <div className="relative flex justify-between px-2 py-0.5 font-mono text-[11px]">
      <div className={`absolute inset-y-0 right-0 ${barColor}`} style={{ width: `${widthPct}%` }} />
      <span className={`relative ${textColor}`}>{formatPrice(price)}</span>
      <span className="relative text-muted-foreground">
        {unit === "usdt" ? formatVolume(value) : value.toFixed(4)}
      </span>
    </div>
  );
}

export function OrderBookPanel({
  exchange,
  market,
  book,
  unit,
}: {
  exchange: string;
  market: string;
  book: OrderBookMessage | undefined;
  unit: OrderBookUnit;
}) {
  const { asksDesc, bids, maxValue, spread } = useMemo(() => {
    const asks = (book?.asks ?? []).slice(0, MAX_LEVELS);
    const bids = (book?.bids ?? []).slice(0, MAX_LEVELS);
    const asksDesc = [...asks].reverse();
    const maxValue = Math.max(
      1e-9,
      ...asks.map((l) => displayValue(l, unit)),
      ...bids.map((l) => displayValue(l, unit)),
    );
    const bestAsk = asks[0]?.[0];
    const bestBid = bids[0]?.[0];
    const spread = bestAsk != null && bestBid != null ? bestAsk - bestBid : null;
    return { asksDesc, bids, maxValue, spread };
  }, [book, unit]);

  return (
    <Card size="sm">
      <CardContent>
        <div className="mb-1 flex items-center gap-1.5">
          <ExchangeIcon exchange={exchange} />
          <span className="text-xs font-medium uppercase text-foreground">{exchange}</span>
          <span className="text-[10px] text-muted-foreground">{market}</span>
        </div>
        {!book ? (
          <p className="py-6 text-center text-[11px] text-muted-foreground">Connecting…</p>
        ) : (
          <div>
            <div className="flex justify-between px-2 text-[10px] uppercase text-muted-foreground">
              <span>Price</span>
              <span>{unit === "usdt" ? "Value" : "Qty"}</span>
            </div>
            <div>
              {asksDesc.map((level) => (
                <Row key={`ask-${level[0]}`} level={level} maxValue={maxValue} unit={unit} side="ask" />
              ))}
            </div>
            <div className="my-1 border-t border-foreground/10 px-2 py-1 text-center font-mono text-[11px] text-muted-foreground">
              spread {spread != null ? formatPrice(spread) : "-"}
            </div>
            <div>
              {bids.map((level) => (
                <Row key={`bid-${level[0]}`} level={level} maxValue={maxValue} unit={unit} side="bid" />
              ))}
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
