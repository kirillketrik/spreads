import { cn } from "@/lib/utils";

const EXCHANGE_LOGOS: Record<string, string> = {
  aster: "/logos/aster.svg",
  binance: "/logos/binance.png",
  bingx: "/logos/bingx.png",
  bitget: "/logos/bitget.png",
  bitunix: "/logos/bitunix.png",
  bybit: "/logos/bybit.svg",
  coinex: "/logos/coinex.png",
  gate: "/logos/gate.png",
  hyperliquid: "/logos/hliquid.png",
  kucoin: "/logos/kucoin.png",
  lighter: "/logos/lighter.png",
  mexc: "/logos/mexc.png",
  okx: "/logos/okx.png",
  ourbit: "/logos/ourbit.png",
  phemex: "/logos/phemex.png",
  pionex: "/logos/pionex.png",
  toobit: "/logos/toobit.png",
  xt: "/logos/xt.png",
};

const DEFAULT_STYLE = { bg: "#52525b", fg: "#f4f4f5" };

export function ExchangeIcon({
  exchange,
  className,
}: {
  exchange: string;
  className?: string;
}) {
  const logo = EXCHANGE_LOGOS[exchange.toLowerCase()];
  if (logo) {
    return (
      // eslint-disable-next-line @next/next/no-img-element -- fixed-size local icon, no need for next/image
      <img
        src={logo}
        alt=""
        aria-hidden="true"
        className={cn("h-4 w-4 shrink-0 rounded-sm object-contain", className)}
      />
    );
  }
  return (
    <span
      aria-hidden="true"
      className={cn(
        "inline-flex h-4 min-w-4 shrink-0 items-center justify-center rounded-md px-0.5 text-[8px] font-bold leading-none tracking-tighter",
        className,
      )}
      style={{ backgroundColor: DEFAULT_STYLE.bg, color: DEFAULT_STYLE.fg }}
    >
      {exchange.slice(0, 2).toUpperCase()}
    </span>
  );
}
