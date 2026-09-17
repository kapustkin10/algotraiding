from __future__ import annotations

import asyncio

import pandas as pd
import requests

from config import settings
from core.errors import MarketDataError

# Public market data is not tied to a user's private account.
# Use the main Bybit public API for candles regardless of whether
# VADIM trades on demo or MISHA trades on mainnet.
MARKET_URL = "https://api.bybit.com"


def _get(url: str, params: dict) -> pd.DataFrame:
    try:
        response = requests.get(url, params=params, timeout=15)
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException as exc:
        raise MarketDataError(f"Bybit market data: {exc}") from exc
    except ValueError as exc:
        raise MarketDataError(f"Bybit market data: некорректный JSON: {exc}") from exc

    if payload.get("retCode") != 0:
        raise MarketDataError(
            f"Bybit market data: {payload.get('retMsg')} ({payload.get('retCode')})"
        )

    rows = payload.get("result", {}).get("list", [])
    if not rows:
        raise MarketDataError("Bybit вернул пустой список свечей")

    # Bybit returns candles newest first.
    rows.reverse()

    df = pd.DataFrame(
        rows,
        columns=[
            "timestamp",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "turnover",
        ],
    )

    df["timestamp"] = pd.to_datetime(
        df["timestamp"].astype("int64"),
        unit="ms",
        utc=True,
    )

    for column in ["open", "high", "low", "close", "volume"]:
        df[column] = pd.to_numeric(df[column], errors="coerce")

    return df[["timestamp", "open", "high", "low", "close", "volume"]]


async def fetch(symbol: str, interval: str, limit: int) -> pd.DataFrame:
    params = {
        "category": settings.category,
        "symbol": symbol.upper(),
        "interval": interval,
        "limit": min(max(int(limit), 1), 1000),
    }

    return await asyncio.to_thread(
        _get,
        f"{MARKET_URL}/v5/market/kline",
        params,
    )
