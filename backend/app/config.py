from dataclasses import dataclass, field


@dataclass(slots=True)
class Settings:
    enabled_exchanges: tuple[str, ...] = (
        "binance",
        "bybit",
        "okx",
        "mexc",
        "bitget",
        "bingx",
        "kucoin",
        "toobit",
    )
    allowed_quotes: tuple[str, ...] = ("USDT", "USDC", "USD")
    stale_after_seconds: float = 15.0
    broadcast_interval_seconds: float = 0.5
    default_alert_threshold_pct: float = 0.5
    history_sample_interval_seconds: float = 5.0
    spread_snapshot_interval_seconds: float = 10.0
    history_retention_hours: float = 168.0


settings = Settings()
