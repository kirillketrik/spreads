import { createColumnHelper } from "@tanstack/react-table";
import type { SpreadRow } from "@/lib/types";
import { formatAgo, formatPct, formatVolume } from "@/lib/format";
import { spreadTextStyle } from "@/lib/spreadColor";
import { ExchangePriceCell } from "./ExchangePriceCell";
import { SymbolLink } from "./SymbolLink";

const columnHelper = createColumnHelper<SpreadRow>();

export const spotColumns = [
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
    size: 130,
    cell: (info) => {
      const row = info.row.original;
      return (
        <ExchangePriceCell
          exchange={row.exchangeA}
          symbol={row.symbol}
          market={row.marketA}
          last={row.priceA}
          bid={row.bidA}
          ask={row.askA}
        />
      );
    },
  }),
  columnHelper.display({
    id: "short",
    header: "Short / Sell",
    size: 130,
    cell: (info) => {
      const row = info.row.original;
      if (row.exchangeB == null) return <span className="text-muted-foreground">-</span>;
      return (
        <ExchangePriceCell
          exchange={row.exchangeB}
          symbol={row.symbol}
          market={row.marketB!}
          last={row.priceB}
          bid={row.bidB}
          ask={row.askB}
        />
      );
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
