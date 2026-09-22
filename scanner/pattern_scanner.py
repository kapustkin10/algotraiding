import json
import pandas as pd
from typing import List, Dict, Any, Optional, Tuple

class PatternScanner:
    """
    Сканер технических фигур (паттернов) на основе конфигурации.
    Принимает список свечей OHLCV и JSON-конфиг с паттернами.
    """
    def __init__(self, config: List[Dict[str, Any]]):
        self.patterns = config
        self.results = []

    def scan(self, candles: List[Dict[str, float]]) -> Dict[str, Any]:
        """
        Основной метод: сканирует свечи и возвращает найденные паттерны.
        candles: список словарей с полями 'open', 'high', 'low', 'close' (и возможно 'timestamp').
        Возвращает словарь с ключами:
          - 'patterns': список найденных паттернов (каждый с id, name, direction, weight_long, weight_short)
          - 'total_long': суммарный вес для лонга
          - 'total_short': суммарный вес для шорта
        """
        self.results = []
        total_long = 0
        total_short = 0

        df = pd.DataFrame(candles)
        if df.empty:
            return {'patterns': [], 'total_long': 0, 'total_short': 0}

        for pattern in self.patterns:
            p_id = pattern['id']
            name = pattern['name']
            p_type = pattern['type']
            weight_long = pattern.get('weight_long', 0)
            weight_short = pattern.get('weight_short', 0)
            cond = pattern.get('conditions', {})

            found = False
            direction = None

            if p_type == 'figure':
                if name.lower() == 'двойное дно':
                    found, direction = self._find_double_bottom(df, cond)
                elif name.lower() == 'двойная вершина':
                    found, direction = self._find_double_top(df, cond)
                elif name.lower() == 'треугольник (сужение)':
                    found, direction = self._find_triangle(df, cond)
            elif p_type == 'candle':
                if name.lower() == 'пин-бар':
                    found, direction = self._find_pinbar(df, cond)
                elif name.lower() == 'поглощение':
                    found, direction = self._find_engulfing(df, cond)

            if found and direction:
                self.results.append({
                    'id': p_id,
                    'name': name,
                    'direction': direction,
                    'weight_long': weight_long if direction == 'long' else 0,
                    'weight_short': weight_short if direction == 'short' else 0
                })
                if direction == 'long':
                    total_long += weight_long
                else:
                    total_short += weight_short

        return {
            'patterns': self.results,
            'total_long': total_long,
            'total_short': total_short
        }

    # ---------- Реализация логики паттернов ----------

    def _find_double_bottom(self, df: pd.DataFrame, cond: Dict) -> Tuple[bool, Optional[str]]:
        """Двойное дно: два минимума на расстоянии 5-20 свечей, второй не ниже первого на 2%,
        цена закрывается выше максимума между ними."""
        min_bars = cond.get('min_bars_between', 5)
        max_bars = cond.get('max_bars_between', 20)
        max_diff = cond.get('max_percent_difference', 0.02)
        lows = df['low'].values
        n = len(lows)
        for i in range(1, n-1):
            if lows[i] < lows[i-1] and lows[i] < lows[i+1]:
                for j in range(i+min_bars, min(i+max_bars+1, n-1)):
                    if lows[j] < lows[j-1] and lows[j] < lows[j+1]:
                        if lows[j] >= lows[i] * (1 - max_diff):
                            neck = max(df['high'].values[i:j+1])
                            if df['close'].iloc[-1] > neck:
                                return True, 'long'
        return False, None

    def _find_double_top(self, df: pd.DataFrame, cond: Dict) -> Tuple[bool, Optional[str]]:
        """Двойная вершина: два максимума, вторая не выше первой на 2%, цена закрывается ниже минимума между ними."""
        min_bars = cond.get('min_bars_between', 5)
        max_bars = cond.get('max_bars_between', 20)
        max_diff = cond.get('max_percent_difference', 0.02)
        highs = df['high'].values
        n = len(highs)
        for i in range(1, n-1):
            if highs[i] > highs[i-1] and highs[i] > highs[i+1]:
                for j in range(i+min_bars, min(i+max_bars+1, n-1)):
                    if highs[j] > highs[j-1] and highs[j] > highs[j+1]:
                        if highs[j] <= highs[i] * (1 + max_diff):
                            neck = min(df['low'].values[i:j+1])
                            if df['close'].iloc[-1] < neck:
                                return True, 'short'
        return False, None

    def _find_triangle(self, df: pd.DataFrame, cond: Dict) -> Tuple[bool, Optional[str]]:
        """Треугольник (сужение): за последние N свечей максимумы снижаются, минимумы растут.
        Пробой диапазона = сигнал."""
        bars = cond.get('bars_for_pattern', 10)
        if len(df) < bars:
            return False, None
        seg = df.iloc[-bars:]
        if len(seg) < 4:
            return False, None

        # The last candle is the breakout candle. Detect convergence on the
        # preceding candles only, then test the last close against that range.
        base = seg.iloc[:-1]
        high_decreasing = float(base['high'].iloc[0]) > float(base['high'].iloc[-1])
        low_increasing = float(base['low'].iloc[0]) < float(base['low'].iloc[-1])
        if not (high_decreasing and low_increasing):
            return False, None
        last_close = float(seg['close'].iloc[-1])
        max_high = float(base['high'].max())
        min_low = float(base['low'].min())
        if last_close > max_high:
            return True, 'long'
        if last_close < min_low:
            return True, 'short'
        return False, None

    def _find_pinbar(self, df: pd.DataFrame, cond: Dict) -> Tuple[bool, Optional[str]]:
        """Пин-бар: тень > 60% длины свечи. Длинная тень вниз = лонг, длинная тень вверх = шорт."""
        shadow_perc = cond.get('shadow_percent', 0.6)
        last = df.iloc[-1]
        high, low, open_, close = last['high'], last['low'], last['open'], last['close']
        body = abs(close - open_)
        total_range = high - low
        if total_range == 0:
            return False, None

        lower_shadow = min(open_, close) - low
        upper_shadow = high - max(open_, close)
        max_shadow = max(lower_shadow, upper_shadow)

        if max_shadow / total_range >= shadow_perc:
            if lower_shadow > upper_shadow:
                return True, 'long'
            else:
                return True, 'short'
        return False, None

    def _find_engulfing(self, df: pd.DataFrame, cond: Dict) -> Tuple[bool, Optional[str]]:
        """Поглощение: текущая свеча перекрывает предыдущую. Зелёная поверх красной = лонг, красная поверх зелёной = шорт."""
        if len(df) < 2:
            return False, None
        prev = df.iloc[-2]
        curr = df.iloc[-1]
        prev_open, prev_close = prev['open'], prev['close']
        curr_open, curr_close = curr['open'], curr['close']
        prev_high, prev_low = prev['high'], prev['low']
        curr_high, curr_low = curr['high'], curr['low']

        if not (curr_high > prev_high and curr_low < prev_low):
            return False, None

        if prev_close < prev_open and curr_close > curr_open:
            return True, 'long'
        elif prev_close > prev_open and curr_close < curr_open:
            return True, 'short'
        return False, None