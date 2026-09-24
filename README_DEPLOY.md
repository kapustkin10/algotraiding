# AlgoTrading — deployment/configuration

## Independent account configuration

The application uses one Telegram bot token, while **Telegram chat, Bybit credentials and Provod credentials are isolated per account**.

Set account names in:

```env
TRADING_ACCOUNTS=VADIM,MAT,MISHA
```

For every name `<NAME>` use:

```env
TELEGRAM_CHAT_<NAME>=...
BYBIT_API_KEY_<NAME>=...
BYBIT_SECRET_KEY_<NAME>=...
BYBIT_ENV_<NAME>=demo|testnet|mainnet
BYBIT_API_VERSION_<NAME>=v5
BYBIT_CATEGORY_<NAME>=linear
PROVOD_API_KEY_<NAME>=...
PROVOD_BASE_URL_<NAME>=https://api.provod.ai/v1
PROVOD_MODEL_<NAME>=...
PROVOD_MAX_TOKENS_<NAME>=10000
```

Example:

```env
TRADING_ACCOUNTS=VADIM,MAT,MISHA
TELEGRAM_CHAT_VADIM=111
BYBIT_API_KEY_VADIM=...
BYBIT_SECRET_KEY_VADIM=...
BYBIT_ENV_VADIM=demo
BYBIT_API_VERSION_VADIM=v5
PROVOD_API_KEY_VADIM=...
PROVOD_MODEL_VADIM=deepseek/deepseek-v4-flash

TELEGRAM_CHAT_MISHA=222
BYBIT_API_KEY_MISHA=...
BYBIT_SECRET_KEY_MISHA=...
BYBIT_ENV_MISHA=mainnet
BYBIT_API_VERSION_MISHA=v5
PROVOD_API_KEY_MISHA=...
PROVOD_MODEL_MISHA=deepseek/deepseek-v4-flash
```

If VADIM's Bybit or Provod is broken, MISHA's runtime account is not constructed from VADIM's credentials and its auto-analysis task remains independent.

## Per-user market settings

Each Telegram account has its own in-memory settings:

- symbol
- selected timeframes
- AI on/off
- pending trade settings

The default symbol comes from `TRADE_SYMBOL` only when a user has not changed it.

A symbol is checked against Bybit public `instruments-info` before it is accepted. Unknown symbols are rejected.

## Important

Do not commit `.env`. For Railway, put the real values into Service → Variables. The application supports optional `PROVOD_MAX_TOKENS_<NAME>` and `PROVOD_TIMEOUT_SECONDS_<NAME>`; defaults are 10000 and 120 seconds.
