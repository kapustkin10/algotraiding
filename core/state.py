from __future__ import annotations
import asyncio
from dataclasses import dataclass


@dataclass
class TradeSettings:
    position_usdt: float = 10.0
    leverage: float = 1.0
    direction_mode: str = "AI"


@dataclass
class UserState:
    trade: TradeSettings
    pending_signal: object | None = None
    pending_created_at: float | None = None
    input_mode: str | None = None
    ai_enabled: bool = False


class StateStore:
    def __init__(self):
        self.users: dict[int, UserState] = {}
        self.locks: dict[int, asyncio.Lock] = {}

    def user(self, uid: int) -> UserState:
        return self.users.setdefault(uid, UserState(TradeSettings()))

    def lock(self, uid: int) -> asyncio.Lock:
        return self.locks.setdefault(uid, asyncio.Lock())

    def clear_signal(self, uid: int):
        state = self.user(uid)
        state.pending_signal = None
        state.pending_created_at = None
        state.input_mode = None
