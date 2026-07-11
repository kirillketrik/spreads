import type { MarketType } from "./types";

function splitSymbol(symbol: string): { base: string; quote: string } | null {
  const [pair] = symbol.split(":"); // strip ccxt's ":SETTLE" suffix off perp symbols
  const [base, quote] = pair.split("/");
  if (!base || !quote) return null;
  return { base, quote };
}

export function getExchangeTradeUrl(
  exchange: string,
  symbol: string,
  market: MarketType,
): string | null {
  const parts = splitSymbol(symbol);
  if (!parts) return null;
  const { base, quote } = parts;

  switch (exchange.toLowerCase()) {
    case "binance":
      return market === "perp"
        ? `https://www.binance.com/en/futures/${base}${quote}`
        : `https://www.binance.com/en/trade/${base}_${quote}`;
    case "bybit":
      return market === "perp"
        ? `https://www.bybit.com/trade/${quote.toLowerCase()}/${base}${quote}`
        : `https://www.bybit.com/en/trade/spot/${base}/${quote}`;
    case "okx":
      return market === "perp"
        ? `https://www.okx.com/trade-swap/${base.toLowerCase()}-${quote.toLowerCase()}-swap`
        : `https://www.okx.com/trade-spot/${base.toLowerCase()}-${quote.toLowerCase()}`;
    case "mexc":
      return market === "perp"
        ? `https://www.mexc.com/futures/${base}_${quote}`
        : `https://www.mexc.com/exchange/${base}_${quote}`;
    case "bitget":
      return market === "perp"
        ? `https://www.bitget.com/futures/usdt/${base}${quote}`
        : `https://www.bitget.com/spot/${base}${quote}`;
    case "bingx":
      return market === "perp"
        ? `https://bingx.com/en/perpetual/${base}-${quote}`
        : `https://bingx.com/en/spot/${base}${quote}`;
    case "kucoin":
      return market === "perp"
        ? `https://www.kucoin.com/futures/trade/${base}${quote}M`
        : `https://www.kucoin.com/trade/${base}-${quote}`;
    case "toobit":
      return market === "perp"
        ? `https://www.toobit.com/en-US/futures/${base}-SWAP-${quote}`
        : `https://www.toobit.com/en-US/spot/${base}${quote}`;
    default:
      return null;
  }
}
