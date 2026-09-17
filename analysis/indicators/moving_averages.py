import pandas as pd

def add_sma(df: pd.DataFrame, periods: list = [7, 14, 28], column: str = "close") -> pd.DataFrame:
    """Добавляет колонки 'sma_{period}' с простыми скользящими средними."""
    for p in periods:
        df[f"sma_{p}"] = df[column].rolling(window=p).mean()
    return df

def add_ema(df: pd.DataFrame, periods: list = [9, 21], column: str = "close") -> pd.DataFrame:
    """Добавляет колонки 'ema_{period}' с экспоненциальными средними."""
    for p in periods:
        df[f"ema_{p}"] = df[column].ewm(span=p, adjust=False).mean()
    return df

def add_moving_averages(df: pd.DataFrame, sma_periods: list = [7, 14, 28], ema_periods: list = [9, 21], column: str = "close") -> pd.DataFrame:
    """Добавляет SMA и EMA с указанными периодами."""
    df = add_sma(df, sma_periods, column)
    df = add_ema(df, ema_periods, column)
    return df