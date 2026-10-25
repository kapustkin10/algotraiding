# Test report — MEXC Spot integration

Date: 2026-10-20

## Automated tests

Command: `python -m unittest discover -s tests -v`

Result: **11/11 tests passed**.

Coverage:
- MEXC REST timeframe mapping matches the published REST interval enum.
- OHLCV parsing, numeric conversion, timestamp ordering, and output schema.
- Request limit clamping (100–1000 candles).
- HTTP/network errors and MEXC error/empty payloads.
- Indicator calculation and readiness checks.
- Unsupported timeframes reported without making an API request.
- One failing MEXC timeframe does not discard successful timeframes.
- MEXC technical report is separate from Bybit scoring and does not change the Bybit signal gate.
- MEXC data errors appear in the technical report without crashing analysis.
- Legacy technical analysis still works when no MEXC snapshot is supplied.

## Static validation

Command: `python -m compileall -q .`

Result: passed.

## Important limitation

The runtime environment used for this test does not have the Telegram, pybit, or OpenAI SDK packages installed, and direct outbound access to `api.mexc.com` is blocked. Therefore these tests use mocked HTTP responses; they do **not** claim a live MEXC API check, Telegram polling test, Bybit order test, or Provod model call. Install dependencies from `requirements.txt` and run the bot in a non-trading/demo setup before deployment.
