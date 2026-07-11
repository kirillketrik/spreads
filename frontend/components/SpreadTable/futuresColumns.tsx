import { createColumnHelper } from "@tanstack/react-table";
import type { SpreadRow } from "@/lib/types";
import { formatAgo, formatPct, formatSignedPct, formatVolume } from "@/lib/format";
import { spreadTextStyle } from "@/lib/spreadColor";
import { ExchangePriceCell } from "./ExchangePriceCell";
import { FundingCell, fundingColor } from "./FundingCell";
import { SymbolLink } from "./SymbolLink";

const columnHelper = createColumnHelper<SpreadRow>();

export const futuresColumns = [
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
          mark={row.markPriceA}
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
          mark={row.markPriceB}
          bid={row.bidB}
          ask={row.askB}
        />
      );
    },
  }),
  columnHelper.accessor("fundingDiffPct", {
    id: "funding",
    header: "Funding",
    size: 150,
    sortUndefined: "last",
    cell: (info) => {
      const row = info.row.original;
      return (
        <div className="flex flex-col gap-1.5">
          <FundingCell
            exchange={row.exchangeA}
            rate={row.fundingRateA}
            nextFundingTime={row.nextFundingTimeA}
          />
          {row.exchangeB && (
            <FundingCell
              exchange={row.exchangeB}
              rate={row.fundingRateB}
              nextFundingTime={row.nextFundingTimeB}
            />
          )}
        </div>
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
