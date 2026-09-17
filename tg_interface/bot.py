from __future__ import annotations

import asyncio
import logging
import time

from telegram import Update
from telegram.ext import Application, ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters

from config import settings
from core.state import StateStore
from market.service import MarketService
from analysis.service import AnalysisService
from trading.service import TradingService
from tg_interface.ui import main_keyboard, signal_keyboard, wait_keyboard, confirm_keyboard, positions_keyboard

log = logging.getLogger(__name__)


class AlgoBot:
    def __init__(self, market: MarketService, analysis: AnalysisService, accounts):
        self.market = market
        self.analysis = analysis
        self.accounts = accounts
        self.state = StateStore()
        self.app: Application | None = None
        self.tasks: list[asyncio.Task] = []

    def account_by_chat(self, chat_id):
        sid = str(chat_id)
        return next((a for a in self.accounts if a.telegram_chat_id == sid), None)

    async def send(self, chat_id, text, reply_markup=None):
        if self.app and chat_id:
            await self.app.bot.send_message(chat_id=chat_id, text=text, reply_markup=reply_markup)

    async def admin(self, text):
        if settings.admin_chat_id:
            try:
                await self.send(settings.admin_chat_id, text)
            except Exception:
                log.exception("Admin notification failed")

    async def notify(self, account, text, keyboard=None):
        await self.send(account.telegram_chat_id, text, keyboard)
        await self.admin(f"👤 {account.name.upper()}\n{text}")

    def trader(self, account):
        return TradingService(account.trader, settings.max_position_size_usdt, settings.max_leverage, settings.min_risk_reward)

    @staticmethod
    def signal_text(signal, trade, ai=True):
        direction = signal.direction if trade.direction_mode == "AI" else trade.direction_mode
        return (
            ("🤖 AI СИГНАЛ" if ai else "🧪 ТЕХНИЧЕСКИЙ СИГНАЛ (БЕЗ AI)") + "\n\n"
            f"📊 {settings.symbol}\n\n"
            f"Сигнал: {signal.direction}\n"
            f"Вход: {signal.entry}\nSL: {signal.stop_loss}\n"
            f"TP1: {signal.take_profit_1}\nTP2: {signal.take_profit_2}\nTP3: {signal.take_profit_3}\n\n"
            f"Размер: {trade.position_usdt:.2f} USDT\nПлечо: {trade.leverage:.1f}x\nНаправление: {direction}\n\n"
            f"{signal.rationale or signal.overview}"
        )

    async def run_analysis(self, account, use_ai: bool):
        uid = int(account.telegram_chat_id)
        state = self.state.user(uid)
        async with self.state.lock(uid):
            try:
                snapshot = await self.market.fetch()
                technical = self.analysis.technical(snapshot)
                await self.notify(account, technical.text, main_keyboard(state.ai_enabled))

                # AI-off mode is persistent. A good technical setup still creates a trade proposal,
                # but the AI is never called. This applies to every future automatic cycle too.
                if not state.ai_enabled or not use_ai:
                    self.state.clear_signal(uid)
                    if technical.should_call_ai:
                        signal = self.analysis.technical_signal(snapshot, technical)
                        if signal:
                            state = self.state.user(uid)
                            state.pending_signal = signal
                            state.pending_created_at = time.time()
                            state.trade.direction_mode = signal.direction
                            await self.notify(account, self.signal_text(signal, state.trade, ai=False), signal_keyboard())
                    return

                if not technical.should_call_ai:
                    self.state.clear_signal(uid)
                    return

                positions = await account.trader.get_positions(settings.symbol)
                position_info = self.position_text(positions) if positions else "Нет открытой позиции."
                result = await self.analysis.analyze(snapshot, position_info, technical=technical)
                self.state.clear_signal(uid)
                state = self.state.user(uid)
                state.pending_signal = result.signal
                state.pending_created_at = time.time()
                state.trade.direction_mode = result.signal.direction if result.signal.direction in {"LONG", "SHORT"} else "AI"

                if result.signal.direction == "WAIT":
                    await self.notify(account, self.signal_text(result.signal, state.trade), wait_keyboard())
                else:
                    await self.notify(account, self.signal_text(result.signal, state.trade), signal_keyboard())
            except Exception as exc:
                self.state.clear_signal(uid)
                msg = f"❌ ОШИБКА АНАЛИЗА | {account.name.upper()} | {type(exc).__name__}: {exc}"
                log.exception(msg)
                await self.notify(account, msg, main_keyboard())

    async def auto_loop(self, account):
        interval = settings.analysis_interval_minutes * 60
        # Fixed wall-clock schedule from .env: 1m => each minute boundary, 5m => :00/:05/...
        while True:
            now = time.time()
            delay = interval - (now % interval)
            await asyncio.sleep(delay)
            await self.run_analysis(account, use_ai=self.state.user(int(account.telegram_chat_id)).ai_enabled)

    def position_text(self, positions):
        if not positions:
            return "Нет открытых позиций."
        return "\n".join(
            f"{p.get('symbol')} {p.get('side')} size={p.get('size')} entry={p.get('avgPrice')} PnL={p.get('unrealisedPnl')}"
            for p in positions
        )

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        account = self.account_by_chat(update.effective_chat.id)
        if account and update.message:
            await update.message.reply_text(f"Бот готов. Аккаунт: {account.name.upper()}", reply_markup=main_keyboard(self.state.user(update.effective_chat.id).ai_enabled))

    async def text(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        account = self.account_by_chat(update.effective_chat.id)
        if not account or not update.message:
            return
        uid = update.effective_chat.id
        state = self.state.user(uid)
        msg = update.message.text.strip()
        try:
            if state.input_mode:
                await self.handle_input(update, state, msg)
                return
            if msg == "📊 Анализ рынка":
                await self.run_analysis(account, state.ai_enabled)
            elif msg == "🧪 Анализ без ИИ":
                state.ai_enabled = False
                await update.message.reply_text("🧪 Режим без AI включён. Хороший технический сетап будет предложен для торговли без вызова AI.", reply_markup=main_keyboard(False))
                await self.run_analysis(account, use_ai=False)
            elif msg in {"🧠 ИИ: ВКЛ", "🚫 Без ИИ: ВКЛ"}:
                state.ai_enabled = not state.ai_enabled
                mode = "ВКЛЮЧЕН" if state.ai_enabled else "ВЫКЛЮЧЕН"
                await update.message.reply_text(
                    f"🧠 Режим AI: {mode}\n\n"
                    + ("После хорошего технического сетапа AI будет вызываться."
                       if state.ai_enabled else
                       "AI больше не будет вызываться после технического анализа, пока ты не включишь его обратно."),
                    reply_markup=main_keyboard(state.ai_enabled),
                )
            elif msg == "📈 Мои позиции":
                await self.show_positions(update, account)
            elif msg == "🔄 Обновить позиции":
                await self.show_positions(update, account)
            elif msg == "⏭ Пропустить":
                self.state.clear_signal(uid)
                await update.message.reply_text("⏭ Сигнал пропущен.", reply_markup=main_keyboard(state.ai_enabled))
            elif msg.startswith("❌ Закрыть "):
                symbol = msg.removeprefix("❌ Закрыть ").strip()
                await self.close_selected(update, account, symbol)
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
            await update.message.reply_text(f"❌ ОШИБКА | {type(exc).__name__}: {exc}", reply_markup=main_keyboard(state.ai_enabled))
            await self.admin(f"❌ ОШИБКА | {account.name.upper()} | {type(exc).__name__}: {exc}")

    async def handle_input(self, update, state, msg):
        mode = state.input_mode
        try:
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
                self.analysis.validate_signal(s)
            else:
                raise ValueError("неизвестный режим ввода")
            state.input_mode = None
            await update.message.reply_text("✅ Сохранено.", reply_markup=signal_keyboard())
        except Exception as exc:
            state.input_mode = None
            await update.message.reply_text(f"❌ {exc}", reply_markup=signal_keyboard())
            account = self.account_by_chat(update.effective_chat.id)
            if account:
                await self.admin(f"❌ ОШИБКА ВВОДА | {account.name.upper()} | {type(exc).__name__}: {exc}")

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
            f"{settings.symbol}\nНаправление: {direction}\nРазмер: {state.trade.position_usdt:.2f} USDT\n"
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
        result, qty, rr = await self.trader(account).place_signal(signal, state.trade.position_usdt, state.trade.leverage, direction)
        order_id = result.get("result", {}).get("orderId")
        # The entry order is asynchronous. We configure TP/SL after a short wait if the position appears.
        position = None
        for _ in range(10):
            positions = await account.trader.get_positions(settings.symbol)
            position = next((p for p in positions if p.get("side") == ("Buy" if direction == "LONG" else "Sell")), None)
            if position:
                break
            await asyncio.sleep(0.5)
        if position:
            try:
                await account.trader.set_partial_tpsl(settings.symbol, int(position.get("positionIdx", 0)), float(position["size"]), signal.take_profit_1, signal.take_profit_2, signal.take_profit_3, signal.stop_loss)
            except Exception as exc:
                await self.admin(f"⚠️ TP/SL ERROR | {account.name.upper()} | {type(exc).__name__}: {exc}")
        else:
            await self.admin(f"⚠️ TP/SL НЕ УСТАНОВЛЕНЫ | {account.name.upper()} | ордер {order_id or '—'} ещё не сформировал позицию")
        text = f"✅ ОРДЕР ОТПРАВЛЕН\n\n{settings.symbol}\nНаправление: {direction}\nРазмер: {qty:.8f}\nOrder ID: {order_id or '—'}\nR/R: {rr:.2f}"
        self.state.clear_signal(uid)
        await self.notify(account, text, main_keyboard(self.state.user(uid).ai_enabled))

    async def show_positions(self, update, account):
        positions = await account.trader.get_positions(settings.symbol)
        if not positions:
            await update.message.reply_text("📈 ПОЗИЦИИ\n\nНет открытых позиций.", reply_markup=main_keyboard(self.state.user(update.effective_chat.id).ai_enabled))
            return
        text = "📈 ПОЗИЦИИ\n\n" + self.position_text(positions)
        symbols = [str(p.get("symbol")) for p in positions]
        await update.message.reply_text(text, reply_markup=positions_keyboard(symbols))

    async def close_selected(self, update, account, symbol):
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
            f"Разница цены: {price_diff:+.6f} USDT\nРазница: {pct:+.3f}%\n"
            f"PnL до комиссий: {pnl:+.6f} USDT"
        )
        await self.notify(account, text, main_keyboard(self.state.user(uid).ai_enabled))

    async def run(self):
        self.app = ApplicationBuilder().token(settings.telegram_token).build()
        self.app.add_handler(CommandHandler("start", self.start))
        self.app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.text))
        await self.app.initialize()
        await self.app.start()
        await self.app.updater.start_polling()
        self.tasks = [asyncio.create_task(self.auto_loop(a)) for a in self.accounts]
        try:
            await asyncio.Event().wait()
        finally:
            for task in self.tasks:
                task.cancel()
            await self.app.updater.stop()
            await self.app.stop()
            await self.app.shutdown()
