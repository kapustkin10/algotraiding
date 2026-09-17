from __future__ import annotations

import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv(override=False)


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


@dataclass(frozen=True)
class AccountConfig:
    name: str
    telegram_chat_id: str
    api_key: str
    api_secret: str
    bybit_env: str


@dataclass(frozen=True)
class Settings:
    symbol: str = env("TRADE_SYMBOL", "XMRUSDT").upper()
    category: str = env("BYBIT_CATEGORY", "linear").lower()
    timeframes: dict[str, str] = field(default_factory=lambda: {"1h": "60", "4h": "240", "1d": "D", "1w": "W"})
    candles_limit: int = int(env("CANDLES_LIMIT", "300"))
    analysis_interval_minutes: int = max(1, int(env("ANALYSIS_INTERVAL_MINUTES", "5")))
    feedback_interval_minutes: int = max(1, int(env("FEEDBACK_INTERVAL_MINUTES", "20")))

    telegram_token: str = env("TELEGRAM_BOT_TOKEN")
    telegram_chat_vadim: str = env("TELEGRAM_CHAT_VADIM")
    telegram_chat_misha: str = env("TELEGRAM_CHAT_MISHA")
    admin_chat_id: str = env("ADMIN_CHAT_ID", env("TELEGRAM_CHAT_ADMIN"))

    provod_api_key: str = env("PROVOD_API_KEY")
    provod_base_url: str = env("PROVOD_BASE_URL", "https://api.provod.ai/v1")
    provod_model: str = env("PROVOD_MODEL", "deepseek/deepseek-v4-flash")
    provod_max_tokens: int = int(env("PROVOD_MAX_TOKENS", "1800"))

    max_position_size_usdt: float = float(env("MAX_POSITION_SIZE_USDT", "50"))
    max_leverage: float = float(env("MAX_LEVERAGE", "5"))
    min_risk_reward: float = float(env("MIN_RISK_REWARD", "1.0"))
    db_path: str = env("STATE_DB_FILE", "data/state.sqlite3")
    stats_csv: str = env("STATS_CSV_FILE", "data/statistics/trades.csv")

    def account(self, name: str, chat_id: str) -> AccountConfig:
        upper = name.upper()
        key = env(f"BYBIT_{upper}_API_KEY")
        secret = env(f"BYBIT_{upper}_API_SECRET") or env(f"BYBIT_{upper}_SECRET_KEY")
        mode = env(f"BYBIT_{upper}_ENV", "demo").lower()
        if mode not in {"demo", "testnet", "mainnet"}:
            raise RuntimeError(f"BYBIT_{upper}_ENV должен быть demo, testnet или mainnet")
        if not chat_id:
            raise RuntimeError(f"TELEGRAM_CHAT_{upper} не задан")
        if not key or not secret:
            raise RuntimeError(f"Для {name} не заданы BYBIT_{upper}_API_KEY / BYBIT_{upper}_API_SECRET")
        return AccountConfig(name=name.lower(), telegram_chat_id=str(chat_id), api_key=key, api_secret=secret, bybit_env=mode)


settings = Settings()
