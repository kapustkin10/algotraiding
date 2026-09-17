# AlgoTrading

Два независимых Telegram-контура и два независимых Bybit API в одном процессе.

## Конфигурация

Оставьте свой существующий `.env` в корне проекта. Архив намеренно не содержит секреты.

```env
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_VADIM=...
TELEGRAM_CHAT_MISHA=...
ADMIN_CHAT_ID=...

BYBIT_VADIM_API_KEY=...
BYBIT_VADIM_API_SECRET=...
BYBIT_VADIM_ENV=demo

BYBIT_MISHA_API_KEY=...
BYBIT_MISHA_API_SECRET=...
BYBIT_MISHA_ENV=mainnet

TRADE_SYMBOL=XMRUSDT
BYBIT_CATEGORY=linear
CANDLES_LIMIT=300
ANALYSIS_INTERVAL_MINUTES=1
FEEDBACK_INTERVAL_MINUTES=20

PROVOD_API_KEY=...
PROVOD_BASE_URL=https://api.provod.ai/v1
PROVOD_MODEL=deepseek/deepseek-v4-flash
PROVOD_MAX_TOKENS=1800

MAX_POSITION_SIZE_USDT=500
MAX_LEVERAGE=10
MIN_RISK_REWARD=1
STATE_DB_FILE=data/state.sqlite3
STATS_CSV_FILE=data/statistics/trades.csv
```

## Pipeline

1. По фиксированному интервалу из `ANALYSIS_INTERVAL_MINUTES` запускается отдельный цикл для Вадима и Миши.
2. Получаются свежие 1h/4h/1d/1w свечи с публичного Bybit market API.
3. Проверяются OHLCV и индикаторы RSI/MACD/SMA/EMA/Volume.
4. Всегда строится технический анализ и отправляется владельцу аккаунта и админу.
5. AI вызывается только если технический фильтр: разница score >= 3 и консенсус >= 3/4.
6. Кнопка `🧪 Анализ без ИИ` делает только пункты 1–4.
7. После LONG/SHORT AI-сигнала появляются параметры сделки, TP/SL, направление, отправка и пропуск.
8. Позиции каждого аккаунта читаются только через его собственный Bybit API.
9. Админ получает анализы, сигналы, успешные ордера, закрытия и ошибки обоих аккаунтов.
10. Закрытие позиции показывает фактическую цену выхода, разницу от входа, процент и PnL до комиссий.
