from __future__ import annotations

import asyncio

import pandas as pd
import requests

from core.errors import MarketDataError

MARKET_URLS = (
    "https://api.bybit.com",
    "https://api.bytick.com",
)
REQUEST_TIMEOUT = (5, 30)
MAX_ATTEMPTS = 3


def _get(path: str, params: dict):
    last_exc = None
    for base_url in MARKET_URLS:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = requests.get(
                    f"{base_url}{path}",
                    params=params,
                    timeout=REQUEST_TIMEOUT,
                )
                response.raise_for_status()
                payload = response.json()
                if payload.get("retCode") != 0:
                    raise MarketDataError(
                        f"Bybit market data: {payload.get('retMsg')} ({payload.get('retCode')})"
                    )
                return payload
            except MarketDataError:
                raise
            except requests.RequestException as exc:
                last_exc = exc
                if attempt < MAX_ATTEMPTS:
                    awaitable_sleep = 0.5 * attempt
                    import time
                    time.sleep(awaitable_sleep)
                    continue
                break
            except ValueError as exc:
                raise MarketDataError(f"Bybit market data: некорректный JSON: {exc}") from exc
    raise MarketDataError(
        f"Bybit market data: не удалось подключиться к API после {MAX_ATTEMPTS} попыток "
        f"на каждом endpoint: {last_exc}"
    )


def _get_kline(url: str, params: dict) -> pd.DataFrame:
    payload = _get(url, params)
    rows = payload.get("result", {}).get("list", [])
    if not rows:
        raise MarketDataError("Bybit вернул пустой список свечей")
    rows.reverse()
    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume", "turnover"])
    df["timestamp"] = pd.to_datetime(df["timestamp"].astype("int64"), unit="ms", utc=True)
    for column in ["open", "high", "low", "close", "volume"]:
        df[column] = pd.to_numeric(df[column], errors="coerce")
    return df[["timestamp", "open", "high", "low", "close", "volume"]]


async def validate_symbol(symbol: str, category: str = "linear") -> None:
    params = {"category": category, "symbol": symbol.upper()}
    payload = await asyncio.to_thread(_get, "/v5/market/instruments-info", params)
    items = payload.get("result", {}).get("list", [])
    if not items:
        raise MarketDataError(f"Такой инструмент не найден на Bybit: {symbol.upper()}")
    status = str(items[0].get("status", "")).upper()
    if status and status not in {"TRADING", "ONLINE"}:
        raise MarketDataError(f"Инструмент {symbol.upper()} найден, но сейчас недоступен для торговли: {status}")


async def fetch(symbol: str, interval: str, limit: int, category: str = "linear") -> pd.DataFrame:
    params = {
        "category": category,
        "symbol": symbol.upper(),
        "interval": interval,
        "limit": min(max(int(limit), 1), 1000),
    }
    return await asyncio.to_thread(_get_kline, "/v5/market/kline", params)
