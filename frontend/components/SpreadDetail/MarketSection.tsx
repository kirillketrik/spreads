import type { MarketType, SymbolExchangeInfo } from "@/lib/types";
import { usePriceHistory } from "@/hooks/usePriceHistory";
import { useOrderBookSocket } from "@/hooks/useOrderBookSocket";
import { PriceChart } from "./PriceChart";
import { OrderBookPanel, type OrderBookUnit } from "./OrderBookPanel";

// One market type (spot or perp) worth of selected exchanges gets its own
// chart + order-book sockets -- /api/history and /ws/orderbook both take a
// single `market` for the whole request, so a mixed spot+perp selection
// (rare, but the exchange picker allows it) is split into one section per
// market rather than trying to force both through one query.
export function MarketSection({
  symbol,
  market,
  entries,
  orderBookUnit,
}: {
  symbol: string;
  market: MarketType;
  entries: SymbolExchangeInfo[];
  orderBookUnit: OrderBookUnit;
}) {
  const exchangeNames = entries.map((e) => e.exchange);
  const series = usePriceHistory(symbol, market, exchangeNames);
  const { booksByExchange } = useOrderBookSocket(symbol, market, exchangeNames);

  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
        {market === "perp" ? "Perpetuals" : "Spot"}
      </h2>
      <div className="rounded-lg bg-card p-3 ring-1 ring-foreground/10">
        <PriceChart series={series} />
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {entries.map((e) => (
          <OrderBookPanel
            key={e.exchange}
            exchange={e.exchange}
            market={e.market}
            book={booksByExchange[e.exchange]}
            unit={orderBookUnit}
          />
        ))}
      </div>
    </section>
  );
}
