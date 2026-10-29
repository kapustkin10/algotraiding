import asyncio
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

# This test exercises the bot's retry policy without requiring the real Telegram
# SDK or any network access in the isolated test environment.
telegram = types.ModuleType("telegram")
telegram.Update = type("Update", (), {})
telegram.KeyboardButton = lambda *args, **kwargs: (args, kwargs)
telegram.ReplyKeyboardMarkup = lambda *args, **kwargs: (args, kwargs)
error_module = types.ModuleType("telegram.error")

class NetworkError(Exception):
    pass

class RetryAfter(Exception):
    def __init__(self, retry_after):
        self.retry_after = retry_after

error_module.NetworkError = NetworkError
error_module.RetryAfter = RetryAfter
ext_module = types.ModuleType("telegram.ext")
ext_module.Application = type("Application", (), {})
ext_module.ApplicationBuilder = type("ApplicationBuilder", (), {})
ext_module.CommandHandler = type("CommandHandler", (), {})
ext_module.ContextTypes = SimpleNamespace(DEFAULT_TYPE=object)
ext_module.MessageHandler = type("MessageHandler", (), {})
ext_module.filters = SimpleNamespace(TEXT=object(), COMMAND=object())
telegram.error = error_module
sys.modules.setdefault("telegram", telegram)
sys.modules.setdefault("telegram.error", error_module)
sys.modules.setdefault("telegram.ext", ext_module)

pybit = types.ModuleType("pybit")
pybit_unified = types.ModuleType("pybit.unified_trading")
pybit_unified.HTTP = type("HTTP", (), {})
pybit.unified_trading = pybit_unified
sys.modules.setdefault("pybit", pybit)
sys.modules.setdefault("pybit.unified_trading", pybit_unified)

openai_stub = types.ModuleType("openai")
openai_stub.OpenAI = object
sys.modules.setdefault("openai", openai_stub)

from tg_interface.bot import AlgoBot
import tg_interface.bot as bot_module


class TelegramResilienceTests(unittest.TestCase):
    def make_bot(self):
        bot = AlgoBot(market=object(), accounts=[])
        bot.app = SimpleNamespace(bot=SimpleNamespace(send_message=AsyncMock()))
        return bot

    def test_network_error_retries_then_succeeds(self):
        bot = self.make_bot()
        bot.app.bot.send_message.side_effect = [NetworkError("connect"), None]
        with patch("tg_interface.bot.asyncio.sleep", new=AsyncMock()):
            asyncio.run(bot.send("123", "hello"))
        self.assertEqual(bot.app.bot.send_message.call_count, 2)

    def test_network_error_stops_after_bounded_attempts(self):
        bot = self.make_bot()
        bot.app.bot.send_message.side_effect = NetworkError("connect")
        with patch("tg_interface.bot.asyncio.sleep", new=AsyncMock()):
            with self.assertRaises(NetworkError):
                asyncio.run(bot.send("123", "hello"))
        self.assertEqual(bot.app.bot.send_message.call_count, 3)

    def test_retry_after_waits_before_retry(self):
        bot = self.make_bot()
        bot.app.bot.send_message.side_effect = [RetryAfter(2), None]
        sleep = AsyncMock()
        with patch("tg_interface.bot.asyncio.sleep", new=sleep):
            asyncio.run(bot.send("123", "hello"))
        sleep.assert_awaited_once_with(2.0)
        self.assertEqual(bot.app.bot.send_message.call_count, 2)

    def test_admin_deduplicates_same_failure_category(self):
        bot = self.make_bot()
        bot.send = AsyncMock()
        with patch.object(bot_module, "settings", SimpleNamespace(admin_chat_id="999")):
            asyncio.run(bot.admin("first details", dedupe_key="telegram-network"))
            asyncio.run(bot.admin("different details", dedupe_key="telegram-network"))
        bot.send.assert_awaited_once_with("999", "first details")


if __name__ == "__main__":
    unittest.main(verbosity=2)
