import { createColumnHelper } from "@tanstack/react-table";
import type { SpreadRow } from "@/lib/types";
import { formatAgo, formatPct, formatSignedPct, formatVolume } from "@/lib/format";
import { spreadTextStyle } from "@/lib/spreadColor";
import { ExchangePriceCell } from "./ExchangePriceCell";
import { FundingCell, fundingColor } from "./FundingCell";
import { SymbolLink } from "./SymbolLink";

const columnHelper = createColumnHelper<SpreadRow>();

// Fair price spread = last traded price vs. the exchange's own mark/fair price.
// Unlike the other spread kinds there is no second exchange leg, so this table
// shows a single exchange's price stack instead of reusing the long/short columns.
export const fairPriceColumns = [
  columnHelper.accessor("symbol", {
    header: "Symbol",
    size: 120,
    cell: (info) => <SymbolLink row={info.row.original} />,
  }),
  columnHelper.accessor("netSpreadPct", {
    header: "Fair Price Spread (after fees)",
    size: 150,
    cell: (info) => {
      const row = info.row.original;
      const range = info.table.options.meta?.absSpreadRange ?? { min: 0, max: 0 };
      return (
        <div className="font-mono">
          <span
            className={row.isStale ? "text-muted-foreground" : undefined}
            style={row.isStale ? undefined : spreadTextStyle(Math.abs(info.getValue()), range)}
          >
            {formatPct(info.getValue())}
          </span>
          <div className="text-[11px] text-red-400">{formatPct(-row.feePct)} fee</div>
          {row.fundingDiffPct != null && (
            <div className={`text-[11px] ${fundingColor(row.fundingDiffPct)}`}>
              {formatSignedPct(row.fundingDiffPct)} funding
            </div>
          )}
        </div>
      );
    },
  }),
  columnHelper.display({
    id: "direction",
    header: "Direction",
    size: 80,
    cell: (info) => {
      const row = info.row.original;
      if (row.priceA == null || row.priceB == null || row.priceA === row.priceB) {
        return <span className="text-muted-foreground">-</span>;
      }
      const isLong = row.priceA < row.priceB;
      return (
        <span className={`font-mono text-xs font-medium ${isLong ? "text-emerald-400" : "text-red-400"}`}>
          {isLong ? "Long" : "Short"}
        </span>
      );
    },
  }),
  columnHelper.display({
    id: "exchange",
    header: "Exchange",
    size: 130,
    cell: (info) => {
      const row = info.row.original;
      return (
        <ExchangePriceCell
          exchange={row.exchangeA}
          symbol={row.symbol}
          market={row.marketA}
          last={row.priceA}
          mark={row.priceB}
          bid={row.bidA}
          ask={row.askA}
        />
      );
    },
  }),
  columnHelper.accessor("fundingDiffPct", {
    id: "funding",
    header: "Funding",
    size: 110,
    sortUndefined: "last",
    cell: (info) => {
      const row = info.row.original;
      return (
        <FundingCell
          exchange={row.exchangeA}
          rate={row.fundingRateA}
          nextFundingTime={row.nextFundingTimeA}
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
