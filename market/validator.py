from __future__ import annotations

import pandas as pd

from core.errors import MarketDataError

REQUIRED = ["timestamp", "open", "high", "low", "close", "volume"]

# The weekly XMRUSDT series can be shorter than the lower timeframes.
# Keep enough history for the indicators that are actually usable on that TF.
MIN_CANDLES_BY_TIMEFRAME = {
    "1w": 14,
}
DEFAULT_MIN_CANDLES = 30


def validate_ohlcv(name: str, df: pd.DataFrame, minimum: int | None = None):
    if df is None or df.empty:
        raise MarketDataError(f"{name}: пустые данные")

    if minimum is None:
        minimum = MIN_CANDLES_BY_TIMEFRAME.get(name, DEFAULT_MIN_CANDLES)

    if len(df) < minimum:
        raise MarketDataError(f"{name}: мало свечей ({len(df)}, нужно {minimum})")

    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise MarketDataError(f"{name}: нет полей {', '.join(missing)}")
    if df[REQUIRED].isna().any().any():
        raise MarketDataError(f"{name}: NaN в OHLCV")
    if (df["close"] <= 0).any():
        raise MarketDataError(f"{name}: некорректная цена")
    if (df["volume"] < 0).any() or float(df["volume"].sum()) <= 0:
        raise MarketDataError(f"{name}: объём отсутствует")
    if df["close"].nunique() < 5:
        raise MarketDataError(f"{name}: цена практически не меняется")
    if not (df["high"] >= df[["open", "close"]].max(axis=1)).all():
        raise MarketDataError(f"{name}: high некорректен")
    if not (df["low"] <= df[["open", "close"]].min(axis=1)).all():
        raise MarketDataError(f"{name}: low некорректен")

    ts = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
    if ts.isna().any() or not ts.is_monotonic_increasing or ts.duplicated().any():
        raise MarketDataError(f"{name}: timestamp некорректен")


def validate_indicators(name: str, df: pd.DataFrame):
    # Every indicator is checked only when there are enough candles to
    # calculate that indicator. This is important for 1w when Bybit returns
    # fewer than 28 weekly candles: SMA28 is legitimately unavailable, while
    # RSI14/SMA14/EMA21/etc. can still be used.
    periods = {
        "rsi": 14,
        "macd": 1,
        "macd_signal": 1,
        "macd_hist": 1,
        "sma_7": 7,
        "sma_14": 14,
        "sma_28": 28,
        "ema_9": 1,
        "ema_21": 1,
        "volume_sma_5": 5,
        "volume_sma_10": 10,
    }

    bad: list[str] = []
    for column, minimum in periods.items():
        if column not in df.columns:
            bad.append(column)
            continue
        if len(df) >= minimum and pd.isna(df.iloc[-1][column]):
            bad.append(column)

    if bad:
        raise MarketDataError(f"{name}: индикаторы не готовы: {', '.join(bad)}")
