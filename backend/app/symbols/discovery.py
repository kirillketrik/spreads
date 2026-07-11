import logging
from dataclasses import dataclass

import ccxt

from app.models.tick import MarketType

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class MarketMeta:
    exchange: str
    raw_symbol: str
    norm_symbol: str
    base: str
    quote: str
    settle: str | None
    market_type: MarketType
    # Base-asset amount represented by one unit of whatever quantity the
    # exchange's own API speaks in. 1.0 for spot and for perps that already
    # quote size directly in the base coin (Binance, Bybit, Bitget, BingX).
    # OKX/MEXC/KuCoin/Toobit perps quote order-book/trade size in "contracts"
    # instead -- ccxt's market discovery already normalizes each exchange's
    # raw multiplier (OKX ctVal, MEXC/Toobit contractSize/contractMultiplier,
    # KuCoin multiplier) into market['contractSize'], so this is free to
    # thread through rather than something each adapter needs to fetch itself.
    contract_size: float = 1.0


# Some exchanges split spot and linear-perp markets across two ccxt classes;
# others expose both under one unified class filtered by market['type']/['swap'].
_PERP_CLASS_OVERRIDE: dict[str, str] = {
    "binance": "binanceusdm",
}


def _spot_markets(exchange_id: str, allowed_quotes: tuple[str, ...]) -> list[MarketMeta]:
    ex = getattr(ccxt, exchange_id)()
    markets = ex.load_markets()
    out = []
    for m in markets.values():
        if m.get("type") != "spot" or not m.get("active", True):
            continue
        if m["quote"] not in allowed_quotes:
            continue
        out.append(
            MarketMeta(
                exchange=exchange_id,
                raw_symbol=m["id"],
                norm_symbol=m["symbol"],
                base=m["base"],
                quote=m["quote"],
                settle=m.get("settle"),
                market_type=MarketType.SPOT,
                contract_size=float(m.get("contractSize") or 1.0),
            )
        )
    return out


def _perp_markets(exchange_id: str, allowed_quotes: tuple[str, ...]) -> list[MarketMeta]:
    class_id = _PERP_CLASS_OVERRIDE.get(exchange_id, exchange_id)
    ex = getattr(ccxt, class_id)()
    markets = ex.load_markets()
    out = []
    for m in markets.values():
        if not m.get("swap") or not m.get("linear", True):
            continue
        if not m.get("active", True):
            continue
        if m["quote"] not in allowed_quotes:
            continue
        out.append(
            MarketMeta(
                exchange=exchange_id,
                raw_symbol=m["id"],
                norm_symbol=m["symbol"],
                base=m["base"],
                quote=m["quote"],
                settle=m.get("settle"),
                market_type=MarketType.PERP,
                contract_size=float(m.get("contractSize") or 1.0),
            )
        )
    return out


def discover_markets(exchange_id: str, allowed_quotes: tuple[str, ...]) -> list[MarketMeta]:
    """Fetch spot + linear-perp market metadata for one exchange via ccxt REST.
    Used only for startup symbol/metadata discovery -- live ticks come from
    hand-written WS adapters, not ccxt's watch* methods."""
    metas: list[MarketMeta] = []
    try:
        metas += _spot_markets(exchange_id, allowed_quotes)
    except Exception:
        logger.exception("%s: failed to discover spot markets", exchange_id)
    try:
        metas += _perp_markets(exchange_id, allowed_quotes)
    except Exception:
        logger.exception("%s: failed to discover perp markets", exchange_id)
    return metas
