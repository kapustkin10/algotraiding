import asyncio
import unittest
from unittest.mock import patch

import requests

from core.errors import MarketDataError
from market import mexc_spot
from tests.test_mexc_spot import sample_payload, Response


class StatusResponse(Response):
    def __init__(self, payload, status_code=200, headers=None):
        super().__init__(payload)
        self.status_code = status_code
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            error = requests.HTTPError(f"HTTP {self.status_code}")
            error.response = self
            raise error


class MexcResilienceTests(unittest.TestCase):
    @patch("market.mexc_spot._wait_for_request_slot")
    @patch("market.mexc_spot.time.sleep")
    @patch("market.mexc_spot.requests.get")
    def test_transient_tls_error_retries_then_succeeds(self, get, sleep, _slot):
        get.side_effect = [
            requests.exceptions.SSLError("TLS alert"),
            StatusResponse(sample_payload(100)),
        ]
        df = mexc_spot._fetch_klines("BTCUSDT", "60m", 100)
        self.assertEqual(len(df), 100)
        self.assertEqual(get.call_count, 2)
        sleep.assert_called_once()

    @patch("market.mexc_spot._register_rate_limit")
    @patch("market.mexc_spot._wait_for_request_slot")
    @patch("market.mexc_spot.time.sleep")
    @patch("market.mexc_spot.requests.get")
    def test_http_429_honors_retry_after_then_succeeds(self, get, sleep, _slot, register_limit):
        get.side_effect = [
            StatusResponse({"msg": "rate limit"}, 429, {"Retry-After": "2"}),
            StatusResponse(sample_payload(100)),
        ]
        df = mexc_spot._fetch_klines("BTCUSDT", "60m", 100)
        self.assertEqual(len(df), 100)
        self.assertEqual(get.call_count, 2)
        sleep.assert_called_once_with(2.0)
        register_limit.assert_called_once_with(2.0)

    @patch("market.mexc_spot._wait_for_request_slot")
    @patch("market.mexc_spot.time.sleep")
    @patch("market.mexc_spot.requests.get")
    def test_http_418_stops_without_retry(self, get, sleep, _slot):
        get.return_value = StatusResponse({"msg": "banned"}, 418)
        with self.assertRaisesRegex(MarketDataError, "HTTP 418"):
            mexc_spot._fetch_klines("BTCUSDT", "60m", 100)
        get.assert_called_once()
        sleep.assert_not_called()

    @patch("market.mexc_spot._wait_for_request_slot")
    @patch("market.mexc_spot.time.sleep")
    @patch("market.mexc_spot.requests.get")
    def test_transient_tls_failure_is_bounded(self, get, sleep, _slot):
        get.side_effect = requests.exceptions.SSLError("TLS alert")
        with self.assertRaisesRegex(MarketDataError, "после 3 попыток"):
            mexc_spot._fetch_klines("BTCUSDT", "60m", 100)
        self.assertEqual(get.call_count, 3)
        self.assertEqual(sleep.call_count, 2)


    @patch("market.mexc_spot._wait_for_request_slot")
    @patch("market.mexc_spot.requests.get")
    def test_different_accounts_symbols_are_fetched_independently(self, get, _slot):
        get.side_effect = lambda url, params, timeout: StatusResponse(
            sample_payload(100)
        )
        async def run_both():
            return await asyncio.gather(
                mexc_spot.fetch_spot_snapshot("BTCUSDT", ("1m",), 100),
                mexc_spot.fetch_spot_snapshot("GRAMUSDT", ("1m",), 100),
            )
        btc, gram = asyncio.run(run_both())
        self.assertEqual(btc.symbol, "BTCUSDT")
        self.assertEqual(gram.symbol, "GRAMUSDT")
        requested_symbols = [call.kwargs["params"]["symbol"] for call in get.call_args_list]
        self.assertCountEqual(requested_symbols, ["BTCUSDT", "GRAMUSDT"])

    @patch("market.mexc_spot._wait_for_request_slot")
    @patch("market.mexc_spot.time.sleep")
    @patch("market.mexc_spot.requests.get")
    def test_server_error_retries_but_bad_request_does_not(self, get, sleep, _slot):
        get.side_effect = [
            StatusResponse({"msg": "temporary"}, 503),
            StatusResponse(sample_payload(100)),
        ]
        self.assertEqual(len(mexc_spot._fetch_klines("BTCUSDT", "60m", 100)), 100)
        self.assertEqual(get.call_count, 2)

        get.reset_mock()
        get.side_effect = None
        sleep.reset_mock()
        get.return_value = StatusResponse({"msg": "bad request"}, 400)
        with self.assertRaisesRegex(MarketDataError, "HTTP 400"):
            mexc_spot._fetch_klines("BTCUSDT", "60m", 100)
        get.assert_called_once()
        sleep.assert_not_called()

    def test_no_market_data_cache_is_used(self):
        # The implementation intentionally has no symbol-agnostic/shared data cache.
        self.assertFalse(hasattr(mexc_spot, "_CACHE"))
        self.assertFalse(hasattr(mexc_spot, "_cache"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
