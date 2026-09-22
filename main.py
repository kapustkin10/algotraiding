from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from config import settings, AccountConfig
from ai.provod_client import ProvodClient
from analysis.service import AnalysisService
from market.service import MarketService
from trading.bybit_trader import BybitTrader
from tg_interface.bot import AlgoBot

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
log = logging.getLogger("algotrading")


@dataclass
class RuntimeAccount:
    name: str
    telegram_chat_id: str
    bybit_env: str
    bybit_api_version: str
    bybit_category: str
    trader: BybitTrader | None
    analysis: AnalysisService
    ai_configured: bool
    config_error: str = ""


def build_accounts(configs: list[AccountConfig]) -> list[RuntimeAccount]:
    result = []
    for config in configs:
        trader = BybitTrader(config) if not config.config_error else None
        ai = ProvodClient(config) if config.provod_api_key else None
        result.append(
            RuntimeAccount(
                name=config.name,
                telegram_chat_id=config.telegram_chat_id,
                bybit_env=config.bybit_env,
                bybit_api_version=config.bybit_api_version,
                bybit_category=config.bybit_category,
                trader=trader,
                analysis=AnalysisService(ai),
                ai_configured=bool(ai and ai.configured),
                config_error=config.config_error,
            )
        )
    return result


def main():
    if not settings.telegram_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN не задан")

    configs = settings.accounts()
    accounts = build_accounts(configs)
    market = MarketService()
    bot = AlgoBot(market, accounts)

    log.info(
        "Starting AlgoTrading | accounts=%s | interval=%sm",
        ",".join(
            f"{a.name}:{a.bybit_env}:{'AI' if a.ai_configured else 'NO-AI'}"
            for a in accounts
        ),
        settings.analysis_interval_minutes,
    )
    asyncio.run(bot.run())


if __name__ == "__main__":
    main()
