from __future__ import annotations
import pandas as pd
from core.errors import MarketDataError

REQUIRED = ["timestamp","open","high","low","close","volume"]

def validate_ohlcv(name: str, df: pd.DataFrame, minimum: int = 100):
    if df is None or df.empty: raise MarketDataError(f"{name}: пустые данные")
    if len(df) < minimum: raise MarketDataError(f"{name}: мало свечей ({len(df)}, нужно {minimum})")
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing: raise MarketDataError(f"{name}: нет полей {', '.join(missing)}")
    if df[REQUIRED].isna().any().any(): raise MarketDataError(f"{name}: NaN в OHLCV")
    if (df["close"] <= 0).any(): raise MarketDataError(f"{name}: некорректная цена")
    if (df["volume"] < 0).any() or float(df["volume"].sum()) <= 0: raise MarketDataError(f"{name}: объём отсутствует")
    if df["close"].nunique() < 5: raise MarketDataError(f"{name}: цена практически не меняется")
    if not (df["high"] >= df[["open","close"]].max(axis=1)).all(): raise MarketDataError(f"{name}: high некорректен")
    if not (df["low"] <= df[["open","close"]].min(axis=1)).all(): raise MarketDataError(f"{name}: low некорректен")
    ts = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
    if ts.isna().any() or not ts.is_monotonic_increasing or ts.duplicated().any(): raise MarketDataError(f"{name}: timestamp некорректен")

def validate_indicators(name: str, df: pd.DataFrame):
    required = ["rsi","macd","macd_signal","macd_hist","sma_7","sma_14","sma_28","ema_9","ema_21","volume_sma_5","volume_sma_10"]
    bad = [c for c in required if c not in df.columns or pd.isna(df.iloc[-1][c])]
    if bad: raise MarketDataError(f"{name}: индикаторы не готовы: {', '.join(bad)}")
