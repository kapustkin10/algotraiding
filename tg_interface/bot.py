from __future__ import annotations

import asyncio
import logging
import time

from telegram import Update
from telegram.error import NetworkError, RetryAfter
from telegram.ext import Application, ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters

from config import settings
from core.state import StateStore, TIMEFRAME_INTERVALS
from market.service import MarketService
from market.mexc_spot import fetch_spot_snapshot
from analysis.service import AnalysisService
from trading.service import TradingService
from tg_interface.ui import (
    main_keyboard, signal_keyboard, wait_keyboard, confirm_keyboard,
    positions_keyboard, settings_keyboard,
)

log = logging.getLogger(__name__)


class AlgoBot:
    def __init__(self, market: MarketService, accounts):
        self.market = market
        self.accounts = accounts
        self.state = StateStore(settings.default_symbol)
        self.app: Application | None = None
        self.tasks: list[asyncio.Task] = []
        self._admin_sent_at: dict[str, float] = {}

    def account_by_chat(self, chat_id):
        sid = str(chat_id)
        return next((a for a in self.accounts if a.telegram_chat_id == sid), None)

    async def _send_with_retry(self, chat_id, text, reply_markup=None):
        """Retry only transient Telegram transport failures, never user/API errors."""
        for attempt in range(3):
            try:
                await self.app.bot.send_message(
                    chat_id=chat_id, text=text, reply_markup=reply_markup
                )
                return
            except RetryAfter as exc:
                if attempt >= 2:
                    raise
                wait = max(0.5, float(getattr(exc, "retry_after", 1)))
                await asyncio.sleep(wait)
            except NetworkError:
                if attempt >= 2:
                    raise
                await asyncio.sleep(0.5 * (2 ** attempt))

    async def send(self, chat_id, text, reply_markup=None):
        if not self.app or not chat_id:
            return
        # Telegram message text is limited; split long diagnostics/reports safely.
        limit = 4000
        text = str(text)
        if len(text) <= limit:
            await self._send_with_retry(chat_id, text, reply_markup)
            return True
        parts = []
        remaining = text
        while remaining:
            if len(remaining) <= limit:
                parts.append(remaining)
                break
            cut = remaining.rfind("\n", 0, limit)
            if cut < 1000:
                cut = limit
            parts.append(remaining[:cut])
            remaining = remaining[cut:].lstrip("\n")
        for index, part in enumerate(parts):
            await self._send_with_retry(
                chat_id, part,
                reply_markup=reply_markup if index == len(parts) - 1 else None,
            )
        return True

    async def admin(self, text, dedupe_key=None):
        # Admin receives errors only. Deduplicate by failure class, not full text,
        # because TLS/DNS error strings often contain changing low-level details.
        if not settings.admin_chat_id:
            return
        now = time.monotonic()
        key = dedupe_key or str(text).split(" | ", 1)[0]
        last = self._admin_sent_at.get(key, 0.0)
        if now - last < 300:
            return
        self._admin_sent_at[key] = now
        # Keep this dictionary bounded in a long-running process.
        if len(self._admin_sent_at) > 500:
            self._admin_sent_at = {
                k: v for k, v in self._admin_sent_at.items() if now - v < 1800
            }
        try:
            await self.send(settings.admin_chat_id, text)
        except Exception:
            log.exception("Admin notification failed")

    async def notify(self, account, text, keyboard=None):
        try:
            await self.send(account.telegram_chat_id, text, keyboard)
            return True
        except Exception as exc:
            log.exception("Telegram notification failed for %s", account.name)
            await self.admin(
                f"❌ TELEGRAM ERROR | {account.name} | {type(exc).__name__}: {exc}",
                dedupe_key="telegram-network-error" if isinstance(exc, NetworkError) else f"telegram:{account.name}:{type(exc).__name__}",
            )
            return False

    def trader(self, account):
        return TradingService(
            account.trader,
            settings.max_position_size_usdt,
            settings.max_leverage,
            settings.min_risk_reward,
        )

    @staticmethod
    def signal_text(symbol, signal, trade, ai=True):
        if not ai:
            header = (
                "🧪 ТЕХНИЧЕСКИЙ СИГНАЛ (БЕЗ AI)\n\n"
                f"📊 {symbol}\n\n"
                f"Сигнал: {signal.direction}\n"
            )
            levels = f"Вход: {signal.entry}\n" if signal.direction in {"LONG", "SHORT"} else ""
            body = signal.rationale or signal.overview
            return header + levels + (f"\n{body}" if body else "")

        direction = signal.direction if trade.direction_mode == "AI" else trade.direction_mode
        header = (
            "🤖 AI СИГНАЛ\n\n"
            f"📊 {symbol}\n\n"
            f"Сигнал: {signal.direction}\n"
        )
        if signal.direction in {"LONG", "SHORT"}:
            levels = (
                f"Вход: {signal.entry}\n"
                f"SL: {signal.stop_loss}\n"
                f"TP1: {signal.take_profit_1}\n"
                f"TP2: {signal.take_profit_2}\n"
                f"TP3: {signal.take_profit_3}\n\n"
            )
        else:
            levels = ""
        body = signal.rationale or signal.overview
        return (
            header
            + levels
            + f"Размер: {trade.position_usdt:.2f} USDT\n"
            f"Плечо: {trade.leverage:.1f}x\n"
            f"Направление: {direction}\n"
            + (f"\n{body}" if body else "")
        )

    async def run_analysis(self, account):
        uid = int(account.telegram_chat_id)
        state = self.state.user(uid)
        async with self.state.lock(uid):
            try:
                if account.trader is None:
                    raise RuntimeError(f"Конфигурация аккаунта не готова: {account.config_error or 'Bybit недоступен'}")
                snapshot = await self.market.fetch(
                    state.symbol,
                    state.timeframes,
                    category=account.bybit_category,
                    candles_limit=settings.candles_limit,
                )
                # MEXC Spot is public market data; it has no effect on the Bybit
                # signal filter and is appended only as an independent analysis.
                mexc_snapshot = await fetch_spot_snapshot(
                    state.symbol, state.timeframes, candles_limit=settings.candles_limit
                )
                if mexc_snapshot.errors:
                    error_summary = " | ".join(
                        f"{tf}: {error}" for tf, error in mexc_snapshot.errors.items()
                    )
                    await self.admin(
                        f"❌ MEXC SPOT DATA ERROR | {account.name} | {state.symbol} | {error_summary}",
                        dedupe_key=f"mexc:{state.symbol}:{','.join(sorted(mexc_snapshot.errors))}",
                    )
                technical = account.analysis.technical(snapshot, mexc_snapshot=mexc_snapshot)
                technical_delivered = await self.notify(
                    account, technical.text, main_keyboard(state.ai_enabled)
                )
                # Do not spend on AI or prepare a trade if the mandatory technical
                # report could not be delivered because Telegram is unreachable.
                if not technical_delivered:
                    self.state.clear_signal(uid)
                    return

                # AI is optional and isolated per account. Technical analysis is always first.
                if not technical.should_call_ai:
                    self.state.clear_signal(uid)
                    return

                if not state.ai_enabled:
                    signal = account.analysis.technical_signal(snapshot, technical)
                    self.state.clear_signal(uid)
                    if signal:
                        state = self.state.user(uid)
                        state.pending_signal = signal
                        state.pending_created_at = time.time()
                        state.trade.direction_mode = signal.direction
                        await self.notify(
                            account,
                            self.signal_text(state.symbol, signal, state.trade, ai=False),
                            signal_keyboard(),
                        )
                    return

                if not account.ai_configured:
                    self.state.clear_signal(uid)
                    await self.notify(
                        account,
                        "⚠️ Для этого аккаунта PROVOD не настроен. AI не вызван.\nТехнический сетап прошёл фильтр, поэтому можно продолжить без AI.",
                        main_keyboard(False),
                    )
                    state.ai_enabled = False
                    signal = account.analysis.technical_signal(snapshot, technical)
                    if signal:
                        state.pending_signal = signal
                        state.pending_created_at = time.time()
                        state.trade.direction_mode = signal.direction
                        await self.notify(account, self.signal_text(state.symbol, signal, state.trade, ai=False), signal_keyboard())
                    return

                positions = await account.trader.get_positions(state.symbol)
                position_info = self.position_text(positions) if positions else "Нет открытой позиции."
                result = await account.analysis.analyze(snapshot, position_info, technical=technical)
                self.state.clear_signal(uid)
                state = self.state.user(uid)
                state.pending_signal = result.signal
                state.pending_created_at = time.time()
                state.trade.direction_mode = result.signal.direction if result.signal.direction in {"LONG", "SHORT"} else "AI"

                if result.signal.direction == "WAIT":
                    await self.notify(account, self.signal_text(state.symbol, result.signal, state.trade), wait_keyboard())
                else:
                    await self.notify(account, self.signal_text(state.symbol, result.signal, state.trade), signal_keyboard())
            except Exception as exc:
                self.state.clear_signal(uid)
                msg = f"❌ ОШИБКА АНАЛИЗА | {account.name} | {type(exc).__name__}: {exc}"
                log.exception(msg)
                await self.admin(msg, dedupe_key=f"analysis:{account.name}:{type(exc).__name__}")
                await self.notify(account, msg, main_keyboard(state.ai_enabled))

    async def auto_loop(self, account, account_index=0):
        interval = settings.analysis_interval_minutes * 60
        # Spread accounts through the configured interval instead of making all
        # accounts hit Bybit, MEXC, Provod and Telegram at the same instant.
        phase = (interval * account_index / max(1, len(self.accounts))) % interval
        while True:
            now = time.time()
            delay = (phase - (now % interval)) % interval
            if delay < 0.5:
                delay = interval
            await asyncio.sleep(delay)
            try:
                if account.trader is not None:
                    await self.run_analysis(account)
            except Exception:
                # Never let one account's cycle kill its independent worker.
                log.exception("Auto analysis crashed for %s", account.name)

    def position_text(self, positions):
        if not positions:
            return "Нет открытых позиций."
        return "\n".join(
            f"{p.get('symbol')} {p.get('side')} size={p.get('size')} "
            f"entry={p.get('avgPrice')} leverage={p.get('leverage') or '—'} "
            f"PnL={p.get('unrealisedPnl')}"
            for p in positions
        )

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        account = self.account_by_chat(update.effective_chat.id)
        if account and update.message:
            state = self.state.user(update.effective_chat.id)
            await update.message.reply_text(
                f"Бот готов. Аккаунт: {account.name}\n"
                f"Монета: {state.symbol}\n"
                f"Таймфреймы: {', '.join(state.timeframes)}\n"
                f"ИИ: {'ВКЛ' if state.ai_enabled else 'ВЫКЛ'}",
                reply_markup=main_keyboard(state.ai_enabled),
            )

    async def text(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        account = self.account_by_chat(update.effective_chat.id)
        if not account or not update.message:
            return
        uid = update.effective_chat.id
        state = self.state.user(uid)
        msg = update.message.text.strip()
        try:
            if state.input_mode:
                await self.handle_input(update, state, msg, account)
                return

            if msg == "📊 Анализ рынка":
                await self.run_analysis(account)
            elif msg == "🪙 Монета":
                state.input_mode = "symbol"
                await update.message.reply_text(
                    f"Текущая монета: {state.symbol}\n\nВведите символ Bybit, например BTCUSDT.\nЕсли такого инструмента нет, запрос будет отклонён.",
                    reply_markup=settings_keyboard(),
                )
            elif msg == "⏱ Таймфреймы":
                state.input_mode = "timeframes"
                await update.message.reply_text(
                    "Введите таймфреймы через пробел.\n"
                    "Доступны: " + ", ".join(TIMEFRAME_INTERVALS) + "\n\n"
                    "Например: 1h 4h 1d 1w",
                    reply_markup=settings_keyboard(),
                )
            elif msg in {"🧠 ИИ: ВЫКЛ", "🤖 ИИ: ВКЛ"}:
                state.ai_enabled = not state.ai_enabled
                mode = "ВКЛЮЧЕН" if state.ai_enabled else "ВЫКЛЮЧЕН"
                await update.message.reply_text(
                    f"🧠 Режим AI: {mode}\n\n"
                    + ("После хорошего технического сетапа будет вызван Provod этого аккаунта."
                       if state.ai_enabled else
                       "AI не будет вызываться. При хорошем техническом сетапе бот предложит торговлю напрямую."),
                    reply_markup=main_keyboard(state.ai_enabled),
                )
            elif msg == "📈 Мои позиции" or msg == "🔄 Обновить позиции":
                await self.show_positions(update, account)
            elif msg == "↩️ Назад":
                await update.message.reply_text("Главное меню.", reply_markup=main_keyboard(state.ai_enabled))
            elif msg == "⏭ Пропустить":
                self.state.clear_signal(uid)
                await update.message.reply_text("⏭ Сигнал пропущен.", reply_markup=main_keyboard(state.ai_enabled))
            elif msg.startswith("❌ Закрыть "):
                await self.close_selected(update, account, msg.removeprefix("❌ Закрыть ").strip())
            elif msg == "💰 Размер позиции" and state.pending_signal:
                state.input_mode = "size"
                await update.message.reply_text(f"Введите размер в USDT (до {settings.max_position_size_usdt}):", reply_markup=signal_keyboard())
            elif msg == "⚡ Плечо" and state.pending_signal:
                state.input_mode = "leverage"
                await update.message.reply_text(f"Введите плечо от 1 до {settings.max_leverage}:", reply_markup=signal_keyboard())
            elif msg == "🎯 TP/SL" and state.pending_signal:
                state.input_mode = "tpsl"
                await update.message.reply_text("Введите: SL TP1 TP2 TP3", reply_markup=signal_keyboard())
            elif msg == "🔀 Направление" and state.pending_signal:
                state.trade.direction_mode = "SHORT" if state.trade.direction_mode == "LONG" else "LONG"
                await update.message.reply_text(f"Направление: {state.trade.direction_mode}", reply_markup=signal_keyboard())
            elif msg == "🚀 Поставить ордер" and state.pending_signal:
                await self.prepare_order(update, account)
            elif msg == "✅ Да, отправить ордер" and state.pending_signal:
                await self.execute_order(update, account)
        except Exception as exc:
            log.exception("handler failed")
            await update.message.reply_text(
                f"❌ ОШИБКА | {type(exc).__name__}: {exc}",
                reply_markup=main_keyboard(state.ai_enabled),
            )
            await self.admin(f"❌ ОШИБКА | {account.name} | {type(exc).__name__}: {exc}", dedupe_key=f"handler:{account.name}:{type(exc).__name__}")

    async def handle_input(self, update, state, msg, account):
        mode = state.input_mode
        try:
            if mode == "symbol":
                symbol = await self.market.validate_symbol(msg, category=account.bybit_category)
                state.symbol = symbol
                state.input_mode = None
                await update.message.reply_text(f"✅ Монета установлена: {symbol}", reply_markup=main_keyboard(state.ai_enabled))
                return

            if mode == "timeframes":
                # Preserve the capital M in 1M (monthly); lowercasing would turn it into 1m.
                raw = msg.replace(",", " ").split()
                values = tuple(
                    dict.fromkeys(tf if tf == "1M" else tf.lower() for tf in raw)
                )
                unknown = [tf for tf in values if tf not in TIMEFRAME_INTERVALS]
                if not values or unknown:
                    raise ValueError("Неизвестные таймфреймы: " + ", ".join(unknown) + ". Доступны: " + ", ".join(TIMEFRAME_INTERVALS))
                state.timeframes = values
                state.input_mode = None
                await update.message.reply_text(f"✅ Таймфреймы: {', '.join(values)}", reply_markup=main_keyboard(state.ai_enabled))
                return

            if mode == "size":
                value = float(msg.replace(",", "."))
                if value <= 0 or value > settings.max_position_size_usdt:
                    raise ValueError(f"Размер должен быть от 0 до {settings.max_position_size_usdt}")
                state.trade.position_usdt = value
            elif mode == "leverage":
                value = float(msg.replace(",", "."))
                if value < 1 or value > settings.max_leverage:
                    raise ValueError(f"Плечо должно быть от 1 до {settings.max_leverage}")
                state.trade.leverage = value
            elif mode == "tpsl":
                vals = [float(x.replace(",", ".")) for x in msg.split()]
                if len(vals) != 4:
                    raise ValueError("нужно ровно 4 числа: SL TP1 TP2 TP3")
                s = state.pending_signal
                s.stop_loss, s.take_profit_1, s.take_profit_2, s.take_profit_3 = vals
                account.analysis.validate_signal(s)
            else:
                raise ValueError("неизвестный режим ввода")
            state.input_mode = None
            await update.message.reply_text("✅ Сохранено.", reply_markup=signal_keyboard())
        except Exception as exc:
            state.input_mode = None
            await update.message.reply_text(f"❌ {exc}", reply_markup=signal_keyboard() if state.pending_signal else main_keyboard(state.ai_enabled))
            await self.admin(f"❌ ОШИБКА ВВОДА | {account.name} | {type(exc).__name__}: {exc}", dedupe_key=f"input:{account.name}:{type(exc).__name__}")

    async def prepare_order(self, update, account):
        state = self.state.user(update.effective_chat.id)
        signal = state.pending_signal
        direction = signal.direction if state.trade.direction_mode == "AI" else state.trade.direction_mode
        risk = abs(signal.entry - signal.stop_loss)
        rr = abs(signal.take_profit_1 - signal.entry) / risk if risk else 0
        if rr < settings.min_risk_reward:
            raise ValueError(f"R/R {rr:.2f} ниже {settings.min_risk_reward}")
        text = (
            "⚠️ ПОДТВЕРЖДЕНИЕ СДЕЛКИ\n\n"
            f"{state.symbol}\nНаправление: {direction}\nРазмер: {state.trade.position_usdt:.2f} USDT\n"
            f"Плечо: {state.trade.leverage:.1f}x\nВход: {signal.entry}\nSL: {signal.stop_loss}\n"
            f"TP1: {signal.take_profit_1}\nTP2: {signal.take_profit_2}\nTP3: {signal.take_profit_3}\nR/R: {rr:.2f}\n\n"
            "Отправить ордер на Bybit?"
        )
        await update.message.reply_text(text, reply_markup=confirm_keyboard())

    async def execute_order(self, update, account):
        uid = update.effective_chat.id
        state = self.state.user(uid)
        signal = state.pending_signal
        direction = signal.direction if state.trade.direction_mode == "AI" else state.trade.direction_mode
        if account.trader is None:
            raise RuntimeError(f"Аккаунт {account.name}: Bybit не настроен")
        result, qty, rr = await self.trader(account).place_signal(
            signal, state.trade.position_usdt, state.trade.leverage, direction, symbol=state.symbol
        )
        order_id = result.get("result", {}).get("orderId")
        position = None
        position_lookup_error = None
        for _ in range(10):
            try:
                positions = await account.trader.get_positions(state.symbol)
                position = next((p for p in positions if p.get("side") == ("Buy" if direction == "LONG" else "Sell")), None)
            except Exception as exc:
                position_lookup_error = exc
            if position:
                break
            await asyncio.sleep(0.5)
        if position:
            try:
                await account.trader.set_partial_tpsl(
                    state.symbol,
                    int(position.get("positionIdx", 0)),
                    float(position["size"]),
                    signal.take_profit_1,
                    signal.take_profit_2,
                    signal.take_profit_3,
                    signal.stop_loss,
                )
            except Exception as exc:
                await self.admin(f"⚠️ TP/SL ERROR | {account.name} | {type(exc).__name__}: {exc}")
        else:
            detail = f"ошибка получения позиции: {position_lookup_error}" if position_lookup_error else "позиция ещё не сформирована"
            await self.admin(f"⚠️ TP/SL НЕ УСТАНОВЛЕНЫ | {account.name} | ордер {order_id or '—'} | {detail}")
        text = f"✅ ОРДЕР ОТПРАВЛЕН\n\n{state.symbol}\nНаправление: {direction}\nРазмер: {qty:.8f}\nOrder ID: {order_id or '—'}\nR/R: {rr:.2f}"
        self.state.clear_signal(uid)
        await self.notify(account, text, main_keyboard(self.state.user(uid).ai_enabled))

    async def show_positions(self, update, account):
        if account.trader is None:
            await update.message.reply_text(f"❌ Аккаунт {account.name}: {account.config_error or 'Bybit не настроен'}", reply_markup=main_keyboard(self.state.user(update.effective_chat.id).ai_enabled))
            return
        positions = await account.trader.get_positions()
        if not positions:
            await update.message.reply_text("📈 ПОЗИЦИИ\n\nНет открытых позиций.", reply_markup=main_keyboard(self.state.user(update.effective_chat.id).ai_enabled))
            return
        text = "📈 ПОЗИЦИИ\n\n" + self.position_text(positions)
        symbols = list(dict.fromkeys(str(p.get("symbol")) for p in positions))
        await update.message.reply_text(text, reply_markup=positions_keyboard(symbols))

    async def close_selected(self, update, account, symbol):
        if account.trader is None:
            raise RuntimeError(f"Аккаунт {account.name}: Bybit не настроен")
        positions = await account.trader.get_positions(symbol)
        if not positions:
            await update.message.reply_text(f"Нет открытой позиции {symbol}.", reply_markup=main_keyboard(self.state.user(update.effective_chat.id).ai_enabled))
            return
        position = positions[0]
        entry = float(position.get("avgPrice") or 0)
        side = position.get("side")
        qty = float(position.get("size") or 0)
        result = await self.trader(account).close_position(position)
        order_id = result.get("result", {}).get("orderId")
        exit_price = await account.trader.get_execution_price(symbol, order_id)
        if exit_price is None:
            exit_price = entry
        price_diff = (exit_price - entry) if side == "Buy" else (entry - exit_price)
        pct = (price_diff / entry * 100) if entry else 0
        pnl = price_diff * qty
        text = (
            "✅ ПОЗИЦИЯ ЗАКРЫТА\n\n"
            f"{symbol}\nНаправление: {'LONG' if side == 'Buy' else 'SHORT'}\nРазмер: {qty:g}\n"
            f"Вход: {entry:g}\nВыход: {exit_price:g}\n"
            f"Разница цены: {price_diff:+.6f}\nРазница: {pct:+.3f}%\n"
            f"PnL до комиссий: {pnl:+.6f} USDT"
        )
        await self.notify(account, text, main_keyboard(self.state.user(update.effective_chat.id).ai_enabled))

    async def run(self):
        self.app = ApplicationBuilder().token(settings.telegram_token).build()
        self.app.add_handler(CommandHandler("start", self.start))
        self.app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.text))
        await self.app.initialize()
        await self.app.start()
        await self.app.updater.start_polling()
        for account in self.accounts:
            if account.config_error:
                await self.notify(account, f"⚠️ АККАУНТ {account.name} НЕ ЗАПУЩЕН\n{account.config_error}", main_keyboard(False))
        self.tasks = [
            asyncio.create_task(self.auto_loop(account, index))
            for index, account in enumerate(self.accounts)
        ]
        try:
            await asyncio.Event().wait()
        finally:
            for task in self.tasks:
                task.cancel()
            await self.app.updater.stop()
            await self.app.stop()
            await self.app.shutdown()
