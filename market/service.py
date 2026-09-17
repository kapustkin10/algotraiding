from __future__ import annotations
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import pandas as pd
from core.errors import MarketDataError
from config import settings
from .bybit_market import fetch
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
    async def fetch(self, progress=None) -> MarketSnapshot:
        async def one(tf, interval):
            if progress: await progress(f"Получаю данные {tf}...")
            df = await fetch(settings.symbol, interval, settings.candles_limit)
            validate_ohlcv(tf, df)
            df = add_rsi(df, 14)
            df = add_macd(df, 12, 26, 9)
            df = add_moving_averages(df, [7,14,28], [9,21])
            df = add_volume_analysis(df, "volume", [5,10,20])
            validate_indicators(tf, df)
            if progress: await progress(f"{tf} готов")
            return tf, df
        results = await asyncio.gather(*(one(tf, interval) for tf, interval in settings.timeframes.items()), return_exceptions=True)
        frames, errors = {}, []
        for result in results:
            if isinstance(result, Exception): errors.append(str(result)); continue
            tf, df = result; frames[tf] = df
        if errors or len(frames) != len(settings.timeframes):
            missing = [tf for tf in settings.timeframes if tf not in frames]
            if missing: errors.append("Не получены таймфреймы: " + ", ".join(missing))
            raise MarketDataError("РЫНОК НЕ ГОТОВ. AI НЕ ВЫЗВАН.\n" + "\n".join(f"• {e}" for e in errors))
        return MarketSnapshot(settings.symbol, frames, datetime.now(timezone.utc))
