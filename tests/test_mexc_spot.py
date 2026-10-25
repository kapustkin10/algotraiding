import asyncio
import unittest
from unittest.mock import patch, Mock

import pandas as pd
import requests

from core.errors import MarketDataError
from market import mexc_spot


def sample_payload(n=100):
    rows = []
    base_ms = 1_700_000_000_000
    price = 100.0
    for i in range(n):
        open_price = price
        close_price = price + (0.15 if i % 3 else -0.08) + (i * 0.001)
        high = max(open_price, close_price) + 0.4
        low = min(open_price, close_price) - 0.4
        rows.append([base_ms + i * 60_000, str(open_price), str(high), str(low), str(close_price), str(10 + i % 7), base_ms + (i + 1) * 60_000 - 1, str(1000 + i)])
        price = close_price
    return rows


class Response:
    def __init__(self, payload, status_error=None):
        self._payload = payload
        self.status_error = status_error

    def raise_for_status(self):
        if self.status_error:
            raise self.status_error

    def json(self):
        return self._payload


class MexcFetchTests(unittest.TestCase):
    def test_rest_timeframes_match_documented_intervals(self):
        self.assertEqual(mexc_spot.MEXC_INTERVALS, {
            "1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m",
            "1h": "60m", "4h": "4h", "1d": "1d", "1w": "1W", "1M": "1M",
        })
        self.assertNotIn("8h", mexc_spot.MEXC_INTERVALS)
        self.assertNotIn("3m", mexc_spot.MEXC_INTERVALS)
        self.assertNotIn("3d", mexc_spot.MEXC_INTERVALS)

    @patch("market.mexc_spot.requests.get")
    def test_fetch_klines_parses_and_sorts(self, get):
        payload = sample_payload(35)[::-1]
        get.return_value = Response(payload)
        df = mexc_spot._fetch_klines("btcusdt", "1m", 35)
        self.assertEqual(list(df.columns), ["timestamp", "open", "high", "low", "close", "volume"])
        self.assertEqual(len(df), 35)
        self.assertTrue(df.timestamp.is_monotonic_increasing)
        self.assertTrue(pd.api.types.is_datetime64_any_dtype(df.timestamp))
        self.assertTrue(pd.api.types.is_numeric_dtype(df.close))
        get.assert_called_once()
        self.assertEqual(get.call_args.kwargs["params"]["symbol"], "BTCUSDT")
        self.assertEqual(get.call_args.kwargs["params"]["limit"], 100)  # minimum request history

    @patch("market.mexc_spot.requests.get")
    def test_limit_is_clamped_to_1000(self, get):
        get.return_value = Response(sample_payload(100))
        mexc_spot._fetch_klines("BTCUSDT", "1m", 5000)
        self.assertEqual(get.call_args.kwargs["params"]["limit"], 1000)

    @patch("market.mexc_spot.requests.get")
    def test_http_error_becomes_market_data_error(self, get):
        get.side_effect = requests.Timeout("timeout")
        with self.assertRaisesRegex(MarketDataError, "запрос не удался"):
            mexc_spot._fetch_klines("BTCUSDT", "1m", 100)

    @patch("market.mexc_spot.requests.get")
    def test_empty_or_error_payload_becomes_market_data_error(self, get):
        get.return_value = Response({"code": 10007, "msg": "invalid symbol"})
        with self.assertRaisesRegex(MarketDataError, "invalid symbol"):
            mexc_spot._fetch_klines("BADPAIR", "1m", 100)
        get.return_value = Response([])
        with self.assertRaisesRegex(MarketDataError, "пустой ответ"):
            mexc_spot._fetch_klines("BTCUSDT", "1m", 100)

    @patch("market.mexc_spot.requests.get")
    def test_async_snapshot_computes_indicators(self, get):
        get.return_value = Response(sample_payload(100))
        snapshot = asyncio.run(mexc_spot.fetch_spot_snapshot("btcusdt", ("1m",), 100))
        self.assertEqual(snapshot.symbol, "BTCUSDT")
        self.assertIn("1m", snapshot.frames)
        self.assertFalse(snapshot.errors)
        frame = snapshot.frames["1m"]
        for col in ("rsi", "macd", "macd_signal", "macd_hist", "sma_7", "sma_14", "sma_28", "ema_9", "ema_21", "volume_sma_10"):
            self.assertIn(col, frame.columns)
            self.assertTrue(pd.notna(frame.iloc[-1][col]), col)

    @patch("market.mexc_spot.requests.get")
    def test_unsupported_timeframe_is_reported_without_request(self, get):
        snapshot = asyncio.run(mexc_spot.fetch_spot_snapshot("BTCUSDT", ("3d", "8h"), 100))
        self.assertEqual(snapshot.frames, {})
        self.assertIn("3d", snapshot.errors)
        self.assertIn("8h", snapshot.errors)
        get.assert_not_called()

    @patch("market.mexc_spot.requests.get")
    def test_one_timeframe_failure_does_not_discard_successful_frame(self, get):
        def side_effect(url, params, timeout):
            if params["interval"] == "5m":
                return Response({"code": 10007, "msg": "invalid symbol"})
            return Response(sample_payload(100))
        get.side_effect = side_effect
        snapshot = asyncio.run(mexc_spot.fetch_spot_snapshot("BTCUSDT", ("1m", "5m"), 100))
        self.assertIn("1m", snapshot.frames)
        self.assertIn("5m", snapshot.errors)


if __name__ == "__main__":
    unittest.main(verbosity=2)
