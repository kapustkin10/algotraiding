from __future__ import annotations

import asyncio
from dataclasses import dataclass, field


DEFAULT_TIMEFRAMES = (
    "1m",
    "3m",
    "5m",
    "15m",
    "30m",
    "1h",
    "2h",
    "4h",
    "6h",
    "12h",
    "1d",
    "3d",
    "1w",
    "1M",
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
    # 3d is built from daily candles because Bybit V5 has no native 3-day interval.
    "3d": None,
    "1w": "W",
    "1M": "M",
}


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
