from app.adapters.base import ExchangeAdapter
from app.adapters.binance import BinanceAdapter
from app.adapters.bingx import BingXAdapter
from app.adapters.bitget import BitgetAdapter
from app.adapters.bybit import BybitAdapter
from app.adapters.kucoin import KuCoinAdapter
from app.adapters.mexc import MEXCAdapter
from app.adapters.okx import OKXAdapter
from app.adapters.toobit import ToobitAdapter

ADAPTER_CLASSES: dict[str, type[ExchangeAdapter]] = {
    "binance": BinanceAdapter,
    "bybit": BybitAdapter,
    "okx": OKXAdapter,
    "mexc": MEXCAdapter,
    "bitget": BitgetAdapter,
    "bingx": BingXAdapter,
    "kucoin": KuCoinAdapter,
    "toobit": ToobitAdapter,
}


def build_adapter(exchange_id: str) -> ExchangeAdapter:
    cls = ADAPTER_CLASSES[exchange_id]
    return cls()
