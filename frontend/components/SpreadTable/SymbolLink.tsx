import Link from "next/link";
import type { SpreadRow } from "@/lib/types";
import { formatSymbol } from "@/lib/format";

// Ticker -> detail page. Styled to read as a normal symbol cell (matches the
// plain span it replaces) rather than a conspicuous link, same restraint
// ExchangeLink already applies to its own in-table links.
export function SymbolLink({ row }: { row: SpreadRow }) {
  const params = new URLSearchParams({ market: row.marketA, a: row.exchangeA });
  if (row.exchangeB) params.set("b", row.exchangeB);
  const href = `/spread/${encodeURIComponent(row.symbol)}?${params.toString()}`;
  return (
    <Link
      href={href}
      className="font-mono font-medium text-foreground hover:text-emerald-400 hover:underline"
    >
      {formatSymbol(row.symbol)}
    </Link>
  );
}
