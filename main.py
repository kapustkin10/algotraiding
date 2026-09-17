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
    trader: BybitTrader


def main():
    if not settings.telegram_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN не задан")

    configs = [
        settings.account("vadim", settings.telegram_chat_vadim),
        settings.account("misha", settings.telegram_chat_misha),
    ]
    accounts = [RuntimeAccount(c.name, c.telegram_chat_id, c.bybit_env, BybitTrader(c)) for c in configs]

    ai = ProvodClient() if settings.provod_api_key else None
    market = MarketService()
    analysis = AnalysisService(ai)
    bot = AlgoBot(market, analysis, accounts)
    log.info("Starting AlgoTrading | symbol=%s | accounts=%s | interval=%sm", settings.symbol, ",".join(f"{a.name}:{a.bybit_env}" for a in accounts), settings.analysis_interval_minutes)
    asyncio.run(bot.run())


if __name__ == "__main__":
    main()
