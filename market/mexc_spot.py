from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd
import requests

from core.errors import MarketDataError
from .validator import validate_ohlcv, validate_indicators
from analysis.indicators.rsi import add_rsi
from analysis.indicators.macd import add_macd
from analysis.indicators.moving_averages import add_moving_averages
from analysis.indicators.volume import add_volume_analysis

BASE_URL = "https://api.mexc.com"
REQUEST_TIMEOUT = (5, 20)
# MEXC spot REST interval identifiers. Unsupported Bybit timeframes are reported,
# not silently approximated or mixed into the Bybit consensus.
MEXC_INTERVALS = {
    "1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m",
    "1h": "60m", "4h": "4h", "1d": "1d",
    "1w": "1W", "1M": "1M",
}


@dataclass
class MEXCSpotSnapshot:
    symbol: str
    frames: dict[str, pd.DataFrame]
    collected_at: datetime
    errors: dict[str, str]


def _fetch_klines(symbol: str, interval: str, limit: int) -> pd.DataFrame:
    try:
        response = requests.get(
            f"{BASE_URL}/api/v3/klines",
            params={"symbol": symbol.upper(), "interval": interval, "limit": min(max(int(limit), 100), 1000)},
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise MarketDataError(f"MEXC spot {symbol} {interval}: запрос не удался: {exc}") from exc

    if not isinstance(payload, list) or not payload:
        detail = payload.get("msg", payload.get("code", payload)) if isinstance(payload, dict) else "пустой ответ"
        raise MarketDataError(f"MEXC spot {symbol} {interval}: {detail}")

    try:
        df = pd.DataFrame(payload)
        # MEXC spot kline response: open time, O, H, L, C, volume, close time, quote volume.
        df = df.iloc[:, [0, 1, 2, 3, 4, 5]].copy()
        df.columns = ["timestamp", "open", "high", "low", "close", "volume"]
        df["timestamp"] = pd.to_datetime(pd.to_numeric(df["timestamp"], errors="raise"), unit="ms", utc=True)
        for col in ("open", "high", "low", "close", "volume"):
            df[col] = pd.to_numeric(df[col], errors="coerce")
        df = df.sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)
        return df[["timestamp", "open", "high", "low", "close", "volume"]]
    except (ValueError, TypeError, IndexError, KeyError) as exc:
        raise MarketDataError(f"MEXC spot {symbol} {interval}: неверный формат свечей: {exc}") from exc


async def fetch_spot_snapshot(symbol: str, timeframes: tuple[str, ...], candles_limit: int = 300) -> MEXCSpotSnapshot:
    frames: dict[str, pd.DataFrame] = {}
    errors: dict[str, str] = {}

    async def one(tf: str):
        interval = MEXC_INTERVALS.get(tf)
        if interval is None:
            raise MarketDataError(f"таймфрейм {tf} не поддерживается MEXC Spot API")
        df = await asyncio.to_thread(_fetch_klines, symbol, interval, candles_limit)
        validate_ohlcv(f"MEXC Spot {tf}", df)
        df = add_rsi(df, 14)
        df = add_macd(df, 12, 26, 9)
        df = add_moving_averages(df, [7, 14, 28], [9, 21])
        df = add_volume_analysis(df, "volume", [5, 10, 20])
        validate_indicators(f"MEXC Spot {tf}", df)
        return tf, df

    results = await asyncio.gather(*(one(tf) for tf in timeframes), return_exceptions=True)
    for tf, result in zip(timeframes, results):
        if isinstance(result, Exception):
            errors[tf] = str(result)
        else:
            key, frame = result
            frames[key] = frame

    return MEXCSpotSnapshot(symbol.upper(), frames, datetime.now(timezone.utc), errors)
