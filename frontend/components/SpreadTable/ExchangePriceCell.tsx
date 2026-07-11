import type { MarketType } from "@/lib/types";
import { formatPrice } from "@/lib/format";
import { ExchangeLink } from "./ExchangeLink";

export function PriceStack({
  last,
  mark,
  bid,
  ask,
}: {
  last: number | null;
  mark?: number | null;
  bid: number | null;
  ask: number | null;
}) {
  return (
    <div className="font-mono text-[11px] leading-tight">
      <div>
        <span className="text-muted-foreground">L</span>{" "}
        <span className="text-foreground/80">{formatPrice(last)}</span>
      </div>
      {mark !== undefined && (
        <div>
          <span className="text-muted-foreground">M</span>{" "}
          <span className="text-foreground/80">{formatPrice(mark)}</span>
        </div>
      )}
      <div>
        <span className="text-muted-foreground">B</span>{" "}
        <span className="text-foreground/80">{formatPrice(bid)}</span>
      </div>
      <div>
        <span className="text-muted-foreground">A</span>{" "}
        <span className="text-foreground/80">{formatPrice(ask)}</span>
      </div>
    </div>
  );
}

// Standard "which exchange, at what prices" cell used by the Long/Short (and
// single-exchange) columns across the Futures, Spot, Fair Price and Funding
// tabs. Omit `mark` for market types that have no mark price (e.g. spot).
export function ExchangePriceCell({
  exchange,
  symbol,
  market,
  last,
  mark,
  bid,
  ask,
}: {
  exchange: string;
  symbol: string;
  market: MarketType;
  last: number | null;
  mark?: number | null;
  bid: number | null;
  ask: number | null;
}) {
  return (
    <div>
      <ExchangeLink exchange={exchange} symbol={symbol} market={market} />
      <PriceStack last={last} mark={mark} bid={bid} ask={ask} />
    </div>
  );
}
