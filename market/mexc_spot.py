from __future__ import annotations

import asyncio
import logging
import random
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd
import requests

from core.errors import MarketDataError
from .validator import validate_ohlcv, validate_indicators
from analysis.indicators.rsi import add_rsi
from analysis.indicators.macd import add_macd
from analysis.indicators.moving_averages import add_moving_averages
from analysis.indicators.volume import add_volume_analysis

BASE_URL = "https://api.mexc.com"
REQUEST_TIMEOUT = (5, 20)
MAX_ATTEMPTS = 3
MAX_CONCURRENT_REQUESTS = 3
MIN_REQUEST_INTERVAL_SECONDS = 0.10
_RETRYABLE_STATUS_CODES = {500, 502, 503, 504}
_REQUEST_SEMAPHORE = threading.BoundedSemaphore(MAX_CONCURRENT_REQUESTS)
_RATE_LOCK = threading.Lock()
_LAST_REQUEST_AT = 0.0
_RATE_LIMIT_UNTIL = 0.0
_LOG = logging.getLogger(__name__)


def _wait_for_request_slot() -> None:
    """Apply process-wide smoothing without sharing/caching users' market data."""
    global _LAST_REQUEST_AT
    with _RATE_LOCK:
        now = time.monotonic()
        if now < _RATE_LIMIT_UNTIL:
            time.sleep(_RATE_LIMIT_UNTIL - now)
        now = time.monotonic()
        wait = MIN_REQUEST_INTERVAL_SECONDS - (now - _LAST_REQUEST_AT)
        if wait > 0:
            time.sleep(wait)
        _LAST_REQUEST_AT = time.monotonic()


def _register_rate_limit(delay: float) -> None:
    """Pause all MEXC requests in this process after any account hits HTTP 429."""
    global _RATE_LIMIT_UNTIL
    with _RATE_LOCK:
        _RATE_LIMIT_UNTIL = max(_RATE_LIMIT_UNTIL, time.monotonic() + max(0.0, delay))


def _retry_delay(attempt: int, response=None) -> float:
    if response is not None:
        retry_after = (getattr(response, "headers", None) or {}).get("Retry-After")
        if retry_after:
            try:
                # Honor the server's instruction, with a cap to avoid a worker
                # hanging indefinitely. A later analysis cycle will try again.
                return max(0.0, float(retry_after))
            except (TypeError, ValueError):
                pass
    return min(4.0, 0.5 * (2 ** (attempt - 1))) + random.uniform(0.0, 0.2)
# MEXC spot REST interval identifiers. Unsupported Bybit timeframes are reported,
# not silently approximated or mixed into the Bybit consensus.
MEXC_INTERVALS = {
    "1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m",
    "1h": "60m", "4h": "4h", "1d": "1d",
    "1w": "1W", "1M": "1M",
}


@dataclass
class MEXCSpotSnapshot:
    symbol: str
    frames: dict[str, pd.DataFrame]
    collected_at: datetime
    errors: dict[str, str]


def _fetch_klines(symbol: str, interval: str, limit: int) -> pd.DataFrame:
    params = {
        "symbol": symbol.upper(),
        "interval": interval,
        "limit": min(max(int(limit), 100), 1000),
    }
    last_error: Exception | None = None

    for attempt in range(1, MAX_ATTEMPTS + 1):
        response = None
        try:
            # A bounded process-wide gate smooths bursts across all account tasks.
            # It deliberately does not cache data: each user's own symbol is fetched
            # independently, and only exact request parameters are sent upstream.
            with _REQUEST_SEMAPHORE:
                _wait_for_request_slot()
                response = requests.get(
                    f"{BASE_URL}/api/v3/klines",
                    params=params,
                    timeout=REQUEST_TIMEOUT,
                )
                status = int(getattr(response, "status_code", 200))
                if status == 418:
                    raise MarketDataError(
                        f"MEXC spot {symbol} {interval}: HTTP 418 — IP временно заблокирован; повторы остановлены"
                    )
                if status == 429:
                    if attempt >= MAX_ATTEMPTS:
                        raise MarketDataError(
                            f"MEXC spot {symbol} {interval}: HTTP 429 — превышен лимит запросов после {attempt} попыток"
                        )
                    delay = _retry_delay(attempt, response)
                    _register_rate_limit(delay)
                    _LOG.warning("MEXC rate limit for %s %s; retry %s/%s in %.2fs", symbol, interval, attempt, MAX_ATTEMPTS, delay)
                    time.sleep(delay)
                    continue
                if status in _RETRYABLE_STATUS_CODES and attempt < MAX_ATTEMPTS:
                    delay = _retry_delay(attempt, response)
                    _LOG.warning("MEXC HTTP %s for %s %s; retry %s/%s in %.2fs", status, symbol, interval, attempt, MAX_ATTEMPTS, delay)
                    time.sleep(delay)
                    continue
                response.raise_for_status()
                payload = response.json()

            if not isinstance(payload, list) or not payload:
                detail = payload.get("msg", payload.get("code", payload)) if isinstance(payload, dict) else "пустой ответ"
                raise MarketDataError(f"MEXC spot {symbol} {interval}: {detail}")

            try:
                df = pd.DataFrame(payload)
                # MEXC spot kline response: open time, O, H, L, C, volume, close time, quote volume.
                df = df.iloc[:, [0, 1, 2, 3, 4, 5]].copy()
                df.columns = ["timestamp", "open", "high", "low", "close", "volume"]
                df["timestamp"] = pd.to_datetime(pd.to_numeric(df["timestamp"], errors="raise"), unit="ms", utc=True)
                for col in ("open", "high", "low", "close", "volume"):
                    df[col] = pd.to_numeric(df[col], errors="coerce")
                df = df.sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)
                return df[["timestamp", "open", "high", "low", "close", "volume"]]
            except (ValueError, TypeError, IndexError, KeyError) as exc:
                raise MarketDataError(f"MEXC spot {symbol} {interval}: неверный формат свечей: {exc}") from exc

        except MarketDataError:
            raise
        except requests.HTTPError as exc:
            last_error = exc
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status == 418:
                raise MarketDataError(
                    f"MEXC spot {symbol} {interval}: HTTP 418 — IP временно заблокирован; повторы остановлены"
                ) from exc
            if attempt >= MAX_ATTEMPTS or (status is not None and status < 500 and status != 429):
                raise MarketDataError(f"MEXC spot {symbol} {interval}: HTTP {status or 'error'}: {exc}") from exc
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            if attempt >= MAX_ATTEMPTS:
                break

        delay = _retry_delay(attempt, response)
        _LOG.warning(
            "MEXC request failed for %s %s (%s/%s): %s; retry in %.2fs",
            symbol, interval, attempt, MAX_ATTEMPTS, type(last_error).__name__, delay,
        )
        time.sleep(delay)

    raise MarketDataError(
        f"MEXC spot {symbol} {interval}: запрос не удался после {MAX_ATTEMPTS} попыток: "
        f"{type(last_error).__name__ if last_error else 'UnknownError'}: {last_error}"
    ) from last_error


async def fetch_spot_snapshot(symbol: str, timeframes: tuple[str, ...], candles_limit: int = 300) -> MEXCSpotSnapshot:
    frames: dict[str, pd.DataFrame] = {}
    errors: dict[str, str] = {}

    async def one(tf: str):
        interval = MEXC_INTERVALS.get(tf)
        if interval is None:
            raise MarketDataError(f"таймфрейм {tf} не поддерживается MEXC Spot API")
        df = await asyncio.to_thread(_fetch_klines, symbol, interval, candles_limit)
        validate_ohlcv(f"MEXC Spot {tf}", df)
        df = add_rsi(df, 14)
        df = add_macd(df, 12, 26, 9)
        df = add_moving_averages(df, [7, 14, 28], [9, 21])
        df = add_volume_analysis(df, "volume", [5, 10, 20])
        validate_indicators(f"MEXC Spot {tf}", df)
        return tf, df

    results = await asyncio.gather(*(one(tf) for tf in timeframes), return_exceptions=True)
    for tf, result in zip(timeframes, results):
        if isinstance(result, Exception):
            errors[tf] = str(result)
        else:
            key, frame = result
            frames[key] = frame

    return MEXCSpotSnapshot(symbol.upper(), frames, datetime.now(timezone.utc), errors)
