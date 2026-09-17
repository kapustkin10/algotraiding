import pandas as pd

def add_volume_analysis(df: pd.DataFrame, volume_column: str = "volume", ma_periods: list = [5, 10, 20]) -> pd.DataFrame:
    """
    Добавляет колонки:
        'volume_sma_{period}'  — SMA объёма
        'volume_ratio_{period}' — отношение текущего объёма к SMA
    """
    for p in ma_periods:
        sma_col = f"volume_sma_{p}"
        ratio_col = f"volume_ratio_{p}"
        df[sma_col] = df[volume_column].rolling(window=p).mean()
        df[ratio_col] = df[volume_column] / df[sma_col]
    return df