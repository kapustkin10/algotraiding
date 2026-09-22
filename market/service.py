from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd

from core.errors import MarketDataError
from .bybit_market import fetch, validate_symbol
from core.state import TIMEFRAME_INTERVALS
from .validator import validate_ohlcv, validate_indicators
from analysis.indicators.rsi import add_rsi
from analysis.indicators.macd import add_macd
from analysis.indicators.moving_averages import add_moving_averages
from analysis.indicators.volume import add_volume_analysis


@dataclass
class MarketSnapshot:
    symbol: str
    frames: dict[str, pd.DataFrame]
    collected_at: datetime


class MarketService:
    async def validate_symbol(self, symbol: str, category: str = "linear") -> str:
        symbol = symbol.strip().upper()
        if not symbol:
            raise MarketDataError("Символ не может быть пустым")
        await validate_symbol(symbol, category)
        return symbol

    async def fetch(self, symbol: str, timeframes: tuple[str, ...], category: str = "linear", candles_limit: int = 300, progress=None) -> MarketSnapshot:
        if not timeframes:
            raise MarketDataError("Не выбран ни один таймфрейм")
        intervals = TIMEFRAME_INTERVALS
        unknown = [tf for tf in timeframes if tf not in intervals]
        if unknown:
            raise MarketDataError("Неизвестные таймфреймы: " + ", ".join(unknown))

        async def one(tf: str):
            if progress:
                await progress(f"Получаю данные {tf}...")

            # Bybit V5 does not expose a native 3-day kline interval.
            # Build 3d candles from daily klines instead.
            if tf == "3d":
                daily_limit = min(max(int(candles_limit) * 3, 30), 1000)
                daily = await fetch(symbol, "D", daily_limit, category=category)
                validate_ohlcv("1d (для 3d)", daily)
                x = daily.copy().set_index("timestamp")
                df = (
                    x.resample("3D", origin="epoch", label="left", closed="left")
                    .agg({
                        "open": "first",
                        "high": "max",
                        "low": "min",
                        "close": "last",
                        "volume": "sum",
                    })
                    .dropna()
                    .reset_index()
                )
                df = df[["timestamp", "open", "high", "low", "close", "volume"]]
            else:
                interval = intervals[tf]
                if interval is None:
                    raise MarketDataError(f"Для {tf} нет нативного Bybit interval")
                df = await fetch(symbol, interval, candles_limit, category=category)

            validate_ohlcv(tf, df)
            df = add_rsi(df, 14)
            df = add_macd(df, 12, 26, 9)
            df = add_moving_averages(df, [7, 14, 28], [9, 21])
            df = add_volume_analysis(df, "volume", [5, 10, 20])
            validate_indicators(tf, df)
            if progress:
                await progress(f"{tf} готов")
            return tf, df

        results = await asyncio.gather(*(one(tf) for tf in timeframes), return_exceptions=True)
        frames, errors = {}, []
        for result in results:
            if isinstance(result, Exception):
                errors.append(str(result))
                continue
            tf, df = result
            frames[tf] = df
        if errors or len(frames) != len(timeframes):
            missing = [tf for tf in timeframes if tf not in frames]
            if missing:
                errors.append("Не получены таймфреймы: " + ", ".join(missing))
            raise MarketDataError("РЫНОК НЕ ГОТОВ. AI НЕ ВЫЗВАН.\n" + "\n".join(f"• {e}" for e in errors))
        return MarketSnapshot(symbol.upper(), frames, datetime.now(timezone.utc))
