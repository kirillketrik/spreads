import type { SymbolExchangeInfo } from "@/lib/types";
import { formatPrice } from "@/lib/format";
import { ExchangeIcon } from "@/components/ExchangeIcon";

export function exchangeKey(exchange: string, market: string): string {
  return `${exchange}:${market}`;
}

export function ExchangeSelector({
  exchanges,
  selected,
  onChange,
}: {
  exchanges: SymbolExchangeInfo[];
  selected: Set<string>;
  onChange: (next: Set<string>) => void;
}) {
  function toggle(key: string) {
    const next = new Set(selected);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    onChange(next);
  }

  if (exchanges.length === 0) {
    return <p className="text-xs text-muted-foreground">No exchanges currently quoting this symbol.</p>;
  }

  return (
    <div className="flex flex-wrap gap-2">
      {exchanges.map((e) => {
        const key = exchangeKey(e.exchange, e.market);
        const active = selected.has(key);
        return (
          <button
            key={key}
            type="button"
            onClick={() => toggle(key)}
            className={`flex items-center gap-1.5 rounded-md px-2 py-1.5 text-xs ring-1 transition-colors ${
              active
                ? "bg-card ring-foreground/20 text-foreground"
                : "bg-transparent ring-foreground/10 text-muted-foreground hover:text-foreground"
            }`}
          >
            <ExchangeIcon exchange={e.exchange} />
            <span className="font-medium uppercase">{e.exchange}</span>
            <span className="text-[10px] text-muted-foreground">{e.market}</span>
            <span className="font-mono text-[11px] text-muted-foreground">{formatPrice(e.last)}</span>
          </button>
        );
      })}
    </div>
  );
}
