from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd

from core.errors import AIError
from models.signal import Signal, parse_signal_response
from scanner.pattern_scanner import PatternScanner
from ai.provod_client import ProvodClient


@dataclass(frozen=True)
class TechnicalResult:
    long_score: float
    short_score: float
    difference: float
    direction: str
    consensus: int
    total_timeframes: int
    should_call_ai: bool
    text: str


@dataclass(frozen=True)
class AnalysisResult:
    signal: Signal
    prompt: str
    raw: str
    created_at: datetime


class AnalysisService:
    """Technical gate first; AI is called only after the gate passes."""

    def __init__(self, ai: ProvodClient | None = None):
        self.ai = ai
        self.patterns: list[dict] = [
            {"id": "double_bottom", "name": "Двойное дно", "type": "figure", "weight_long": 2, "weight_short": 0,
             "conditions": {"min_bars_between": 5, "max_bars_between": 20, "max_percent_difference": 0.02}},
            {"id": "double_top", "name": "Двойная вершина", "type": "figure", "weight_long": 0, "weight_short": 2,
             "conditions": {"min_bars_between": 5, "max_bars_between": 20, "max_percent_difference": 0.02}},
            {"id": "triangle", "name": "Треугольник (сужение)", "type": "figure", "weight_long": 1, "weight_short": 1,
             "conditions": {"bars_for_pattern": 10}},
            {"id": "pinbar", "name": "Пин-бар", "type": "candle", "weight_long": 1, "weight_short": 1,
             "conditions": {"shadow_percent": 0.6}},
            {"id": "engulfing", "name": "Поглощение", "type": "candle", "weight_long": 1, "weight_short": 1,
             "conditions": {}},
        ]

    @staticmethod
    def _tf_score(df) -> tuple[float, float]:
        x = df.iloc[-1]
        long_score = 0.0
        short_score = 0.0
        close = float(x.close)

        # Trend versus moving averages.
        for col in ("sma_7", "sma_14", "sma_28", "ema_9", "ema_21"):
            value = x[col]
            # A long timeframe may not have enough candles for SMA28.
            # Do not turn an unavailable indicator into an exception or a
            # false bullish/bearish point.
            if value is None or not pd.notna(value):
                continue
            v = float(value)
            if close > v:
                long_score += 1
            elif close < v:
                short_score += 1

        # MACD direction and histogram.
        if float(x.macd) > float(x.macd_signal) and float(x.macd_hist) > 0:
            long_score += 2
        elif float(x.macd) < float(x.macd_signal) and float(x.macd_hist) < 0:
            short_score += 2

        # RSI: avoid treating extreme overbought/oversold as a blind entry.
        rsi = float(x.rsi)
        if 52 <= rsi < 70:
            long_score += 1
        elif 30 < rsi <= 48:
            short_score += 1

        # Volume confirmation.
        vol = float(x.volume)
        vol_ma_value = x.volume_sma_10
        if vol_ma_value is None or not pd.notna(vol_ma_value):
            vol_ma = 0.0
        else:
            vol_ma = float(vol_ma_value)
        if vol_ma > 0 and vol > vol_ma:
            if close > float(df.iloc[-2].close):
                long_score += 1
            elif close < float(df.iloc[-2].close):
                short_score += 1

        return round(long_score, 1), round(short_score, 1)

    def technical(self, snapshot) -> TechnicalResult:
        scores: dict[str, tuple[float, float]] = {}
        lines: list[str] = []
        scanner = PatternScanner(self.patterns)

        for tf, df in snapshot.frames.items():
            long_tf, short_tf = self._tf_score(df)
            pattern_result = scanner.scan(df[["open", "high", "low", "close"]].to_dict("records"))
            patterns = pattern_result.get("patterns", [])
            # Figures are part of the technical score as explicit confirmations.
            long_tf = round(long_tf + float(pattern_result.get("total_long", 0)), 1)
            short_tf = round(short_tf + float(pattern_result.get("total_short", 0)), 1)
            scores[tf] = (long_tf, short_tf)
            names = ", ".join(f"{p['name']}:{p['direction']}" for p in patterns) or "нет"
            lines.append(f"{tf}: LONG {long_tf:.1f} | SHORT {short_tf:.1f} | паттерны: {names}")

        long_score = round(sum(v[0] for v in scores.values()), 1)
        short_score = round(sum(v[1] for v in scores.values()), 1)
        diff = round(long_score - short_score, 1)
        direction = "LONG" if diff > 0 else "SHORT" if diff < 0 else "WAIT"
        total = len(scores)
        long_consensus = sum(1 for l, s in scores.values() if l > s)
        short_consensus = sum(1 for l, s in scores.values() if s > l)
        consensus = max(long_consensus, short_consensus) if direction != "WAIT" else 0

        # Agreed relaxed threshold: score difference >= 3 and 3/4 TF consensus.
        should = abs(diff) >= 3.0 and consensus >= min(3, total)
        decision = "ВЫЗВАТЬ AI" if should else "AI НЕ ВЫЗЫВАТЬ"
        reason = (
            f"разница {abs(diff):.1f} >= 3.0 и консенсус {consensus}/{total}"
            if should else
            f"разница {abs(diff):.1f} < 3.0 или консенсус {consensus}/{total} < 3"
        )
        text = (
            "🧪 ТЕХНИЧЕСКИЙ АНАЛИЗ\n\n"
            f"Направление: {direction}\n"
            f"LONG score: {long_score:.1f}\n"
            f"SHORT score: {short_score:.1f}\n"
            f"Разница: {diff:+.1f}\n"
            f"LONG консенсус: {long_consensus}/{total}\n"
            f"SHORT консенсус: {short_consensus}/{total}\n"
            f"Общий консенсус: {consensus}/{total}\n\n"
            + "\n".join(lines)
            + f"\n\nРешение: {decision}\nПричина: {reason}"
        )
        return TechnicalResult(long_score, short_score, diff, direction, consensus, total, should, text)

    def technical_signal(self, snapshot, technical: TechnicalResult | None = None) -> Signal | None:
        """Build a deterministic trade proposal from the technical gate, without AI."""
        technical = technical or self.technical(snapshot)
        if not technical.should_call_ai or technical.direction not in {"LONG", "SHORT"}:
            return None

        # Use 1h as execution frame and 4h as structural confirmation when available.
        frames = [snapshot.frames[k] for k in ("1h", "4h") if k in snapshot.frames]
        if not frames:
            frames = list(snapshot.frames.values())[:2]
        if not frames:
            return None
        entry = float(frames[0].iloc[-1].close)
        lookback = 20
        if technical.direction == "LONG":
            structural_low = min(float(df.tail(lookback).low.min()) for df in frames)
            stop = structural_low
            if stop >= entry:
                stop = entry * 0.99
            risk = entry - stop
            tp1, tp2, tp3 = entry + 1.5 * risk, entry + 2.5 * risk, entry + 4.0 * risk
        else:
            structural_high = max(float(df.tail(lookback).high.max()) for df in frames)
            stop = structural_high
            if stop <= entry:
                stop = entry * 1.01
            risk = stop - entry
            tp1, tp2, tp3 = entry - 1.5 * risk, entry - 2.5 * risk, entry - 4.0 * risk

        signal = Signal(
            direction=technical.direction,
            overview="Технический сетап прошёл фильтр без вызова AI.",
            entry=entry, stop_loss=stop,
            take_profit_1=tp1, take_profit_2=tp2, take_profit_3=tp3,
            rationale=(
                f"Технический фильтр: {technical.direction}, "
                f"LONG {technical.long_score:.1f} / SHORT {technical.short_score:.1f}, "
                f"разница {technical.difference:+.1f}, консенсус {technical.consensus}/{technical.total_timeframes}. "
                "Уровни рассчитаны от текущей цены и структурного экстремума последних 20 свечей 1h/4h. "
                "Цели: 1.5R / 2.5R / 4R."
            ),
            liquidity="средняя",
        )
        self.validate_signal(signal)
        return signal

    def build_prompt(self, snapshot, position_info: str = "", news_info: str = "") -> str:
        out = [f"MARKET {snapshot.symbol}", f"UTC={snapshot.collected_at.isoformat()}"]
        for tf, df in snapshot.frames.items():
            x = df.iloc[-1]
            ls, ss = self._tf_score(df)
            recent = df.tail(5)[["open", "high", "low", "close", "volume"]].round(6).to_dict("records")
            pattern_result = PatternScanner(self.patterns).scan(df[["open", "high", "low", "close"]].to_dict("records"))
            pattern_text = ", ".join(f"{p['name']}:{p['direction']}" for p in pattern_result.get("patterns", [])) or "нет"
            out.extend([
                f"[{tf}]",
                f"O={x.open} H={x.high} L={x.low} C={x.close} V={x.volume}",
                f"RSI={x.rsi:.2f} MACD={x.macd:.5f}/{x.macd_signal:.5f}/{x.macd_hist:.5f}",
                f"SMA={x.sma_7:.4f}/{x.sma_14:.4f}/{x.sma_28:.4f} EMA={x.ema_9:.4f}/{x.ema_21:.4f}",
                f"VOLMA={x.volume_sma_5:.4f}/{x.volume_sma_10:.4f} SCORE={ls:.1f}/{ss:.1f}",
                f"PATTERNS={pattern_text}",
                f"RECENT={recent}",
            ])
        out.extend(["[POSITION]", position_info or "Нет открытой позиции.", "[NEWS]", news_info or "Новости не предоставлены."])
        return "\n".join(out)

    async def analyze(self, snapshot, position_info: str = "", news_info: str = "", technical: TechnicalResult | None = None) -> AnalysisResult:
        technical = technical or self.technical(snapshot)
        if not technical.should_call_ai:
            raise AIError("Технический фильтр не пропустил сетап. AI НЕ ВЫЗВАН.")
        if self.ai is None:
            raise AIError("AI-клиент не настроен")
        prompt = self.build_prompt(snapshot, position_info, news_info)
        raw = await self.ai.ask(prompt)
        signal = parse_signal_response(raw)
        self.validate_signal(signal)
        return AnalysisResult(signal, prompt, raw, datetime.now(timezone.utc))

    @staticmethod
    def validate_signal(s: Signal) -> None:
        if s.direction not in {"LONG", "SHORT", "WAIT"}:
            raise AIError("AI вернул неизвестное направление")
        if s.direction == "WAIT":
            return
        vals = [s.entry, s.stop_loss, s.take_profit_1, s.take_profit_2, s.take_profit_3]
        if any(v is None for v in vals):
            raise AIError("AI дал LONG/SHORT без всех уровней")
        if s.direction == "LONG" and not s.stop_loss < s.entry < s.take_profit_1 <= s.take_profit_2 <= s.take_profit_3:
            raise AIError("AI дал некорректные уровни LONG")
        if s.direction == "SHORT" and not s.stop_loss > s.entry > s.take_profit_1 >= s.take_profit_2 >= s.take_profit_3:
            raise AIError("AI дал некорректные уровни SHORT")
