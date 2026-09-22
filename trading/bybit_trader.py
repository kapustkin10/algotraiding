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
        """Get open linear positions reliably for mainnet/testnet/demo.

        Important: Demo Trading supports this endpoint, but we deliberately do
        not send ``limit=200`` here. The endpoint defaults to a valid limit and
        omitting optional parameters avoids an unnecessary source of 400s on
        some demo-account/API combinations.
        """
        import hashlib
        import hmac
        import time
        from urllib.parse import urlencode
        import requests

        normalized = symbol.strip().upper() if symbol else None
        errors: list[str] = []

        if self.category != "linear":
            raise RuntimeError(f"Bybit positions: unsupported category={self.category}")

        # First use the official pybit connector with the minimal documented
        # request. If that fails, make the exact same V5 request directly. This
        # protects the analysis cycle from connector-specific request issues.
        requests_to_try: list[dict] = []
        if normalized:
            requests_to_try.append({"category": "linear", "symbol": normalized})
            requests_to_try.append({"category": "linear", "settleCoin": "USDT"})
        else:
            requests_to_try.append({"category": "linear", "settleCoin": "USDT"})

        async def pybit_request(params):
            return await self._call(self.session.get_positions, **params)

        async def raw_request(params):
            recv_window = "5000"
            timestamp = str(int(time.time() * 1000))
            query = urlencode(sorted(params.items()))
            payload = timestamp + self.session.api_key + recv_window + query
            signature = hmac.new(
                self.session.api_secret.encode("utf-8"),
                payload.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            if self.bybit_env == "demo":
                base_url = "https://api-demo.bybit.com"
            elif self.bybit_env == "testnet":
                base_url = "https://api-testnet.bybit.com"
            else:
                base_url = "https://api.bybit.com"
            headers = {
                "X-BAPI-API-KEY": self.session.api_key,
                "X-BAPI-TIMESTAMP": timestamp,
                "X-BAPI-RECV-WINDOW": recv_window,
                "X-BAPI-SIGN": signature,
                "X-BAPI-SIGN-TYPE": "2",
            }
            return await asyncio.to_thread(
                lambda: requests.get(
                    base_url + "/v5/position/list",
                    params=params,
                    headers=headers,
                    timeout=15,
                ).json()
            )

        response = None
        for params in requests_to_try:
            # pybit attempt
            try:
                candidate = await pybit_request(params)
                if candidate.get("retCode") in (None, 0):
                    response = candidate
                    break
                errors.append(f"pybit retCode={candidate.get('retCode')} retMsg={candidate.get('retMsg')} params={params}")
            except Exception as exc:
                errors.append(f"pybit {type(exc).__name__}: {exc}; params={params}")

            # Direct V5 fallback
            try:
                candidate = await raw_request(params)
                if candidate.get("retCode") in (None, 0):
                    response = candidate
                    break
                errors.append(f"raw retCode={candidate.get('retCode')} retMsg={candidate.get('retMsg')} params={params}")
            except Exception as exc:
                errors.append(f"raw {type(exc).__name__}: {exc}; params={params}")

        if response is None:
            raise RuntimeError(
                "Bybit positions: не удалось получить позиции. "
                + " | ".join(errors)
            )

        positions = [
            p for p in response.get("result", {}).get("list", [])
            if float(p.get("size") or 0) > 0
        ]
        if normalized:
            positions = [
                p for p in positions
                if str(p.get("symbol", "")).upper() == normalized
            ]
        return positions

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
