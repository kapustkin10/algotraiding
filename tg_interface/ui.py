from telegram import ReplyKeyboardMarkup, KeyboardButton


def main_keyboard(ai_enabled: bool = False):
    ai_button = "🧠 ИИ: ВЫКЛ" if ai_enabled else "🤖 ИИ: ВКЛ"
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("📊 Анализ рынка")],
            [KeyboardButton("🪙 Монета"), KeyboardButton("⏱ Таймфреймы")],
            [KeyboardButton(ai_button)],
            [KeyboardButton("📈 Мои позиции")],
        ],
        resize_keyboard=True,
    )


def settings_keyboard():
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("🪙 Монета"), KeyboardButton("⏱ Таймфреймы")],
            [KeyboardButton("↩️ Назад")],
        ],
        resize_keyboard=True,
    )


def signal_keyboard():
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("💰 Размер позиции"), KeyboardButton("⚡ Плечо")],
            [KeyboardButton("🎯 TP/SL"), KeyboardButton("🔀 Направление")],
            [KeyboardButton("🚀 Поставить ордер")],
            [KeyboardButton("⏭ Пропустить")],
        ],
        resize_keyboard=True,
    )


def confirm_keyboard():
    return ReplyKeyboardMarkup(
        [[KeyboardButton("✅ Да, отправить ордер"), KeyboardButton("⏭ Пропустить")]],
        resize_keyboard=True,
    )


def wait_keyboard():
    return ReplyKeyboardMarkup([[KeyboardButton("⏭ Пропустить")]], resize_keyboard=True)


def positions_keyboard(symbols):
    rows = [[KeyboardButton(f"❌ Закрыть {s}")] for s in symbols]
    rows.append([KeyboardButton("🔄 Обновить позиции")])
    rows.append([KeyboardButton("↩️ Назад")])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)
