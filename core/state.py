from __future__ import annotations

import asyncio
from dataclasses import dataclass, field


DEFAULT_TIMEFRAMES = (
    "1h",
    "4h",
    "1d",
    "1w",
)

TIMEFRAME_INTERVALS = {
    "1m": "1",
    "3m": "3",
    "5m": "5",
    "15m": "15",
    "30m": "30",
    "1h": "60",
    "2h": "120",
    "4h": "240",
    "6h": "360",
    "12h": "720",
    "1d": "D",
    # Bybit has no native 3d interval; MarketService aggregates daily candles.
    "3d": None,
    "1w": "W",
    "1M": "M",
}

AVAILABLE_TIMEFRAMES = tuple(TIMEFRAME_INTERVALS.keys())


@dataclass
class TradeSettings:
    position_usdt: float = 10.0
    leverage: float = 1.0
    direction_mode: str = "AI"


@dataclass
class UserState:
    trade: TradeSettings = field(default_factory=TradeSettings)
    symbol: str = "XMRUSDT"
    timeframes: tuple[str, ...] = DEFAULT_TIMEFRAMES
    pending_signal: object | None = None
    pending_created_at: float | None = None
    input_mode: str | None = None
    ai_enabled: bool = False


class StateStore:
    def __init__(self, default_symbol: str = "XMRUSDT"):
        self.default_symbol = default_symbol.upper()
        self.users: dict[int, UserState] = {}
        self.locks: dict[int, asyncio.Lock] = {}

    def user(self, uid: int) -> UserState:
        return self.users.setdefault(
            int(uid),
            UserState(symbol=self.default_symbol),
        )

    def lock(self, uid: int) -> asyncio.Lock:
        return self.locks.setdefault(int(uid), asyncio.Lock())

    def clear_signal(self, uid: int):
        state = self.user(uid)
        state.pending_signal = None
        state.pending_created_at = None
        state.input_mode = None
