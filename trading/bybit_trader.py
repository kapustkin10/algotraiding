from __future__ import annotations

import asyncio
from decimal import Decimal, ROUND_DOWN
from pybit.unified_trading import HTTP
from config import settings


class BybitTrader:
    def __init__(self, account):
        self.account_name = account.name
        self.bybit_env = account.bybit_env
        self.api_version = account.bybit_api_version
        self.category = account.bybit_category
        self.symbol = settings.default_symbol
        self.session = HTTP(
            testnet=self.bybit_env == "testnet",
            demo=self.bybit_env == "demo",
            api_key=account.bybit_api_key,
            api_secret=account.bybit_secret_key,
        )

    async def _call(self, fn, **kwargs):
        return await asyncio.to_thread(fn, **kwargs)

    async def get_positions(self, symbol: str | None = None):
        kw = {"category": self.category}
        if symbol:
            kw["symbol"] = symbol
        else:
            kw["settleCoin"] = "USDT"
        response = await self._call(self.session.get_positions, **kw)
        if response.get("retCode") not in (None, 0):
            raise RuntimeError(f"Bybit positions: {response.get('retMsg')} ({response.get('retCode')})")
        return [p for p in response.get("result", {}).get("list", []) if float(p.get("size") or 0) > 0]

    async def get_instrument_rules(self, symbol: str):
        r = await self._call(self.session.get_instruments_info, category=self.category, symbol=symbol)
        if r.get("retCode") not in (None, 0):
            raise RuntimeError(f"Bybit instrument: {r.get('retMsg')}")
        items = r.get("result", {}).get("list", [])
        if not items:
            raise RuntimeError(f"Информация по инструменту {symbol} не найдена")
        x = items[0]
        return {
            "qty_step": Decimal(x["lotSizeFilter"]["qtyStep"]),
            "min_qty": Decimal(x["lotSizeFilter"]["minOrderQty"]),
            "tick_size": Decimal(x["priceFilter"]["tickSize"]),
        }

    @staticmethod
    def _floor(value, step: Decimal) -> Decimal:
        return (Decimal(str(value)) / step).to_integral_value(rounding=ROUND_DOWN) * step

    async def set_leverage(self, symbol: str, leverage: float):
        lev = str(float(leverage))
        try:
            return await self._call(self.session.set_leverage, category=self.category, symbol=symbol, buyLeverage=lev, sellLeverage=lev)
        except Exception as exc:
            if "not modified" in str(exc).lower():
                return {"retCode": 0, "retMsg": "already set"}
            raise

    async def place_order(self, symbol, direction, qty, leverage, entry=None):
        await self.set_leverage(symbol, leverage)
        rules = await self.get_instrument_rules(symbol)
        q = self._floor(qty, rules["qty_step"])
        if q < rules["min_qty"]:
            raise ValueError(f"Количество {q} меньше minOrderQty={rules['min_qty']}")
        side = "Buy" if direction.upper() == "LONG" else "Sell"
        params = {
            "category": self.category,
            "symbol": symbol,
            "side": side,
            "orderType": "Limit" if entry is not None else "Market",
            "qty": format(q, "f"),
            "positionIdx": 0,
        }
        if entry is not None:
            params.update(price=format(self._floor(entry, rules["tick_size"]), "f"), timeInForce="GTC")
        return await self._call(self.session.place_order, **params)

    async def set_partial_tpsl(self, symbol, position_idx, size, tp1, tp2, tp3, sl):
        rules = await self.get_instrument_rules(symbol)
        q = self._floor(size, rules["qty_step"])
        if q <= 0:
            return
        first = self._floor(q * Decimal("0.30"), rules["qty_step"])
        second = self._floor(q * Decimal("0.30"), rules["qty_step"])
        third = q - first - second
        for part, tp in ((first, tp1), (second, tp2), (third, tp3)):
            if part < rules["min_qty"]:
                continue
            await self._call(
                self.session.set_trading_stop,
                category=self.category,
                symbol=symbol,
                tpslMode="Partial",
                positionIdx=int(position_idx),
                takeProfit=format(self._floor(tp, rules["tick_size"]), "f"),
                stopLoss=format(self._floor(sl, rules["tick_size"]), "f"),
                tpSize=format(part, "f"),
                slSize=format(part, "f"),
                tpOrderType="Market",
                slOrderType="Market",
            )

    async def close_position(self, position):
        side = "Sell" if position.get("side") == "Buy" else "Buy"
        return await self._call(
            self.session.place_order,
            category=self.category,
            symbol=position["symbol"],
            side=side,
            orderType="Market",
            qty=position["size"],
            reduceOnly=True,
            positionIdx=int(position.get("positionIdx", 0)),
        )

    async def get_execution_price(self, symbol: str, order_id: str | None):
        if not order_id:
            return None
        for _ in range(4):
            try:
                r = await self._call(self.session.get_executions, category=self.category, symbol=symbol, orderId=order_id, limit=50)
                rows = r.get("result", {}).get("list", [])
                if rows:
                    qty = sum(float(x.get("execQty") or 0) for x in rows)
                    if qty > 0:
                        return sum(float(x.get("execPrice") or 0) * float(x.get("execQty") or 0) for x in rows) / qty
            except Exception:
                pass
            await asyncio.sleep(0.5)
        return None
