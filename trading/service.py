from __future__ import annotations
from core.errors import RiskError


class TradingService:
    def __init__(self, trader, max_position_usdt=50.0, max_leverage=5.0, min_rr=1.0):
        self.trader = trader
        self.max_position_usdt = max_position_usdt
        self.max_leverage = max_leverage
        self.min_rr = min_rr

    async def place_signal(self, signal, position_usdt, leverage, direction, symbol: str | None = None):
        if not signal or direction not in {"LONG", "SHORT"}:
            raise RiskError("Нет корректного торгового сигнала")
        size = float(position_usdt)
        lev = float(leverage)
        if size <= 0 or size > self.max_position_usdt:
            raise RiskError(f"Размер позиции должен быть 0 < size <= {self.max_position_usdt}")
        if lev < 1 or lev > self.max_leverage:
            raise RiskError(f"Плечо должно быть от 1 до {self.max_leverage}x")
        entry, sl = float(signal.entry), float(signal.stop_loss)
        tp1, tp2, tp3 = map(float, (signal.take_profit_1, signal.take_profit_2, signal.take_profit_3))
        if direction == "LONG" and not sl < entry < tp1 <= tp2 <= tp3:
            raise RiskError("Некорректные LONG уровни")
        if direction == "SHORT" and not sl > entry > tp1 >= tp2 >= tp3:
            raise RiskError("Некорректные SHORT уровни")
        risk = abs(entry - sl)
        reward = abs(tp1 - entry)
        rr = reward / risk if risk else 0
        if rr < self.min_rr:
            raise RiskError(f"R/R {rr:.2f} ниже минимума {self.min_rr}")
        qty = (size * lev) / entry
        result = await self.trader.place_order(symbol or self.trader.symbol, direction, qty, lev, entry)
        return result, qty, rr

    async def close_position(self, position):
        return await self.trader.close_position(position)
