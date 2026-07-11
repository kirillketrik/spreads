import type { MarketType } from "@/lib/types";
import { getExchangeTradeUrl } from "@/lib/exchangeLinks";
import { ExchangeIcon } from "@/components/ExchangeIcon";

export function ExchangeLink({
  exchange,
  symbol,
  market,
}: {
  exchange: string;
  symbol: string;
  market: MarketType;
}) {
  const url = getExchangeTradeUrl(exchange, symbol, market);
  if (!url) {
    return (
      <span className="inline-flex items-center gap-1 text-foreground/80 uppercase">
        <ExchangeIcon exchange={exchange} />
        {exchange}
      </span>
    );
  }
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      onClick={(e) => e.stopPropagation()}
      className="inline-flex items-center gap-1 text-foreground/80 uppercase hover:text-emerald-400 hover:underline"
      title={`Open ${symbol} ${market} on ${exchange}`}
    >
      <ExchangeIcon exchange={exchange} />
      {exchange}
    </a>
  );
}
