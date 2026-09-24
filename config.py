from __future__ import annotations

import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv(override=False)


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def env_int(name: str, default: int) -> int:
    return int(env(name, str(default)))


def env_float(name: str, default: float) -> float:
    return float(env(name, str(default)))


@dataclass(frozen=True)
class AccountConfig:
    name: str
    telegram_chat_id: str
    bybit_api_key: str
    bybit_secret_key: str
    bybit_env: str
    bybit_api_version: str
    bybit_category: str
    provod_api_key: str
    provod_base_url: str
    provod_model: str
    provod_max_tokens: int
    provod_timeout_seconds: int
    config_error: str = ""


@dataclass(frozen=True)
class Settings:
    # These are global infrastructure settings. User-specific symbol/timeframes
    # live in StateStore and are never shared between accounts.
    default_symbol: str = env("TRADE_SYMBOL", "XMRUSDT").upper()
    default_category: str = env("BYBIT_CATEGORY", "linear").lower()
    default_timeframes: dict[str, str] = field(
        default_factory=lambda: {"1h": "60", "4h": "240", "1d": "D", "1w": "W"}
    )
    candles_limit: int = max(100, min(1000, env_int("CANDLES_LIMIT", 300)))
    analysis_interval_minutes: int = max(1, env_int("ANALYSIS_INTERVAL_MINUTES", 5))
    feedback_interval_minutes: int = max(1, env_int("FEEDBACK_INTERVAL_MINUTES", 20))

    telegram_token: str = env("TELEGRAM_BOT_TOKEN")
    admin_chat_id: str = env("ADMIN_CHAT_ID", env("TELEGRAM_CHAT_ADMIN"))

    # Names are configurable. VADIM,MISHA is the default for backward compatibility.
    account_names: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            x.strip().upper()
            for x in env("TRADING_ACCOUNTS", "VADIM,MISHA").split(",")
            if x.strip()
        )
    )

    max_position_size_usdt: float = env_float("MAX_POSITION_SIZE_USDT", 50)
    max_leverage: float = env_float("MAX_LEVERAGE", 5)
    min_risk_reward: float = env_float("MIN_RISK_REWARD", 1.0)
    db_path: str = env("STATE_DB_FILE", "data/state.sqlite3")
    stats_csv: str = env("STATS_CSV_FILE", "data/statistics/trades.csv")

    def account(self, name: str) -> AccountConfig:
        """Build one completely isolated account configuration.

        Preferred convention:
          TELEGRAM_CHAT_<NAME>
          BYBIT_API_KEY_<NAME>
          BYBIT_SECRET_KEY_<NAME>
          BYBIT_ENV_<NAME>
          BYBIT_API_VERSION_<NAME>
          BYBIT_CATEGORY_<NAME>
          PROVOD_API_KEY_<NAME>
          PROVOD_BASE_URL_<NAME>
          PROVOD_MODEL_<NAME>
          PROVOD_MAX_TOKENS_<NAME>

        Legacy BYBIT_<NAME>_* variables are accepted as a migration fallback.
        """
        upper = name.upper()

        chat_id = env(f"TELEGRAM_CHAT_{upper}")
        bybit_key = env(f"BYBIT_API_KEY_{upper}") or env(f"BYBIT_{upper}_API_KEY")
        bybit_secret = env(f"BYBIT_SECRET_KEY_{upper}") or env(f"BYBIT_{upper}_API_SECRET") or env(f"BYBIT_{upper}_SECRET_KEY")
        bybit_env = (env(f"BYBIT_ENV_{upper}") or env(f"BYBIT_{upper}_ENV", "demo")).lower()
        bybit_api_version = env(f"BYBIT_API_VERSION_{upper}", "v5").lower()
        bybit_category = env(f"BYBIT_CATEGORY_{upper}", self.default_category).lower()

        provod_key = env(f"PROVOD_API_KEY_{upper}")
        # Legacy global Provod settings are only a compatibility fallback for one account.
        if not provod_key and len(self.account_names) == 1:
            provod_key = env("PROVOD_API_KEY")
        provod_base_url = env(f"PROVOD_BASE_URL_{upper}", env("PROVOD_BASE_URL", "https://api.provod.ai/v1"))
        provod_model = env(f"PROVOD_MODEL_{upper}", env("PROVOD_MODEL", "deepseek/deepseek-v4-flash"))
        provod_max_tokens = max(4096, env_int(f"PROVOD_MAX_TOKENS_{upper}", env_int("PROVOD_MAX_TOKENS", 10000)))
        provod_timeout_seconds = max(30, env_int(f"PROVOD_TIMEOUT_SECONDS_{upper}", env_int("PROVOD_TIMEOUT_SECONDS", 120)))

        errors = []
        if not chat_id:
            errors.append(f"TELEGRAM_CHAT_{upper} не задан")
        if not bybit_key or not bybit_secret:
            errors.append(f"не заданы BYBIT_API_KEY_{upper} / BYBIT_SECRET_KEY_{upper}")
        if bybit_env not in {"demo", "testnet", "mainnet"}:
            errors.append(f"BYBIT_ENV_{upper} должен быть demo, testnet или mainnet")
        if bybit_api_version != "v5":
            errors.append(f"BYBIT_API_VERSION_{upper}: поддерживается только v5")

        return AccountConfig(
            name=upper,
            telegram_chat_id=str(chat_id),
            bybit_api_key=bybit_key,
            bybit_secret_key=bybit_secret,
            bybit_env=bybit_env,
            bybit_api_version=bybit_api_version,
            bybit_category=bybit_category,
            provod_api_key=provod_key,
            provod_base_url=provod_base_url,
            provod_model=provod_model,
            provod_max_tokens=provod_max_tokens,
            provod_timeout_seconds=provod_timeout_seconds,
            config_error="; ".join(errors),
        )

    def accounts(self) -> list[AccountConfig]:
        configs: list[AccountConfig] = []
        seen: set[str] = set()
        for name in self.account_names:
            if name in seen:
                continue
            seen.add(name)
            configs.append(self.account(name))
        if not configs:
            raise RuntimeError("TRADING_ACCOUNTS пуст")
        return configs


settings = Settings()
