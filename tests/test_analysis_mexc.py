import sys
import types
import unittest
from datetime import datetime, timezone

# Unit tests do not need the real Provod SDK/network.
if "openai" not in sys.modules:
    openai_stub = types.ModuleType("openai")
    openai_stub.OpenAI = object
    sys.modules["openai"] = openai_stub

import pandas as pd
from analysis.service import AnalysisService
from analysis.indicators.rsi import add_rsi
from analysis.indicators.macd import add_macd
from analysis.indicators.moving_averages import add_moving_averages
from analysis.indicators.volume import add_volume_analysis
from market.service import MarketSnapshot
from market.mexc_spot import MEXCSpotSnapshot


def make_frame(n=100, start=100.0):
    close = [start + i * 0.15 + (0.25 if i % 4 == 0 else -0.05) for i in range(n)]
    rows = []
    for i, c in enumerate(close):
        o = c - 0.08
        rows.append({
            "timestamp": pd.Timestamp("2025-01-01", tz="UTC") + pd.Timedelta(minutes=i),
            "open": o, "high": max(o, c) + 0.3, "low": min(o, c) - 0.3,
            "close": c, "volume": 10 + i % 5,
        })
    df = pd.DataFrame(rows)
    df = add_rsi(df, 14)
    df = add_macd(df, 12, 26, 9)
    df = add_moving_averages(df, [7, 14, 28], [9, 21])
    df = add_volume_analysis(df, "volume", [5, 10, 20])
    return df


class AnalysisMexcTests(unittest.TestCase):
    def test_mexc_is_separate_and_does_not_change_bybit_gate(self):
        bybit = MarketSnapshot("BTCUSDT", {"1h": make_frame(), "4h": make_frame(start=150)}, datetime.now(timezone.utc))
        mexc = MEXCSpotSnapshot("BTCUSDT", {"1h": make_frame(start=200), "4h": make_frame(start=250)}, datetime.now(timezone.utc), {})
        service = AnalysisService()
        base = service.technical(bybit)
        combined_report = service.technical(bybit, mexc_snapshot=mexc)
        self.assertEqual(base.long_score, combined_report.long_score)
        self.assertEqual(base.short_score, combined_report.short_score)
        self.assertEqual(base.direction, combined_report.direction)
        self.assertEqual(base.should_call_ai, combined_report.should_call_ai)
        self.assertIn("MEXC SPOT — ОТДЕЛЬНЫЙ АНАЛИЗ", combined_report.text)
        self.assertIn("MEXC Spot консенсус по ТФ", combined_report.text)

    def test_mexc_errors_appear_in_report_without_crashing(self):
        bybit = MarketSnapshot("BTCUSDT", {"1h": make_frame()}, datetime.now(timezone.utc))
        mexc = MEXCSpotSnapshot("BTCUSDT", {}, datetime.now(timezone.utc), {"1h": "network timeout"})
        result = AnalysisService().technical(bybit, mexc_snapshot=mexc)
        self.assertIn("данные MEXC недоступны (network timeout)", result.text)
        self.assertIn("Общий консенсус", result.text)  # existing Bybit TF consensus remains unchanged

    def test_no_mexc_snapshot_preserves_legacy_report(self):
        bybit = MarketSnapshot("BTCUSDT", {"1h": make_frame()}, datetime.now(timezone.utc))
        result = AnalysisService().technical(bybit)
        self.assertNotIn("MEXC SPOT", result.text)
        self.assertIn("BTCUSDT", result.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
