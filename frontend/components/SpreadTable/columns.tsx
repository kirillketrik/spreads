import { createColumnHelper } from "@tanstack/react-table";
import type { SpreadRow } from "@/lib/types";
import { formatAgo, formatPct, formatPrice, formatVolume } from "@/lib/format";
import { spreadTextStyle } from "@/lib/spreadColor";
import { ExchangeLink } from "./ExchangeLink";
import { SymbolLink } from "./SymbolLink";

const columnHelper = createColumnHelper<SpreadRow>();

export const columns = [
  columnHelper.accessor("symbol", {
    header: "Symbol",
    size: 120,
    cell: (info) => <SymbolLink row={info.row.original} />,
  }),
  columnHelper.accessor("netSpreadPct", {
    header: "Spread (after fees)",
    size: 150,
    cell: (info) => {
      const row = info.row.original;
      const range = info.table.options.meta?.spreadRange ?? { min: 0, max: 0 };
      return (
        <div className="font-mono">
          <span
            className={row.isStale ? "text-muted-foreground" : undefined}
            style={row.isStale ? undefined : spreadTextStyle(info.getValue(), range)}
          >
            {formatPct(info.getValue())}
          </span>
          <div className="text-[11px] text-red-400">{formatPct(-row.feePct)} fee</div>
        </div>
      );
    },
  }),
  columnHelper.display({
    id: "long",
    header: "Long / Buy",
    size: 220,
    cell: (info) => {
      const row = info.row.original;
      return (
        <div>
          <div>
            <ExchangeLink exchange={row.exchangeA} symbol={row.symbol} market={row.marketA} />
            <span className="ml-1 text-xs text-muted-foreground">{row.marketA}</span>
          </div>
          <div className="font-mono text-xs text-muted-foreground">
            {formatPrice(row.priceA)}
            {row.bidA != null && (
              <span className="ml-1">
                (B {formatPrice(row.bidA)} / A {formatPrice(row.askA)})
              </span>
            )}
          </div>
        </div>
      );
    },
  }),
  columnHelper.display({
    id: "short",
    header: "Short / Sell",
    size: 220,
    cell: (info) => {
      const row = info.row.original;
      if (row.exchangeB == null) return <span className="text-muted-foreground">mark price</span>;
      return (
        <div>
          <div>
            <ExchangeLink exchange={row.exchangeB} symbol={row.symbol} market={row.marketB!} />
            <span className="ml-1 text-xs text-muted-foreground">{row.marketB}</span>
          </div>
          <div className="font-mono text-xs text-muted-foreground">
            {formatPrice(row.priceB)}
            {row.bidB != null && (
              <span className="ml-1">
                (B {formatPrice(row.bidB)} / A {formatPrice(row.askB)})
              </span>
            )}
          </div>
        </div>
      );
    },
  }),
  columnHelper.display({
    id: "funding",
    header: "Funding",
    size: 170,
    cell: (info) => {
      const row = info.row.original;
      if (row.fundingRateA == null && row.fundingRateB == null) {
        return <span className="text-muted-foreground">-</span>;
      }
      if (row.fundingRateA != null && row.fundingRateB != null) {
        return (
          <span className="font-mono text-xs text-muted-foreground">
            {(row.fundingRateA * 100).toFixed(4)}% / {(row.fundingRateB * 100).toFixed(4)}%
          </span>
        );
      }
      const rate = row.fundingRateA ?? row.fundingRateB!;
      return <span className="font-mono text-xs text-muted-foreground">{(rate * 100).toFixed(4)}%</span>;
    },
  }),
  columnHelper.accessor("volumeA", {
    header: "Volume",
    size: 100,
    cell: (info) => (
      <span className="font-mono text-xs text-muted-foreground">{formatVolume(info.getValue())}</span>
    ),
  }),
  columnHelper.accessor("exchangeCount", {
    header: "Exch.",
    size: 60,
    cell: (info) => (
      <span className="font-mono text-xs text-muted-foreground">{info.getValue()}</span>
    ),
  }),
  columnHelper.accessor("ts", {
    header: "Time",
    size: 70,
    cell: (info) => (
      <span className="font-mono text-xs text-muted-foreground">{formatAgo(info.getValue())}</span>
    ),
  }),
];
