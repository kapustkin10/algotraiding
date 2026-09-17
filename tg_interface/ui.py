from telegram import ReplyKeyboardMarkup, KeyboardButton


def main_keyboard(ai_enabled: bool = False):
    ai_button = "🧠 ИИ: ВКЛ" if ai_enabled else "🚫 Без ИИ: ВКЛ"
    return ReplyKeyboardMarkup(
        [[KeyboardButton("📊 Анализ рынка")],
         [KeyboardButton(ai_button)],
         [KeyboardButton("📈 Мои позиции")]],
        resize_keyboard=True,
    )


def signal_keyboard():
    return ReplyKeyboardMarkup(
        [[KeyboardButton("💰 Размер позиции"), KeyboardButton("⚡ Плечо")],
         [KeyboardButton("🎯 TP/SL"), KeyboardButton("🔀 Направление")],
         [KeyboardButton("🚀 Поставить ордер")],
         [KeyboardButton("⏭ Пропустить")]], resize_keyboard=True)


def confirm_keyboard():
    return ReplyKeyboardMarkup([[KeyboardButton("✅ Да, отправить ордер"), KeyboardButton("⏭ Пропустить")]], resize_keyboard=True)


def wait_keyboard():
    return ReplyKeyboardMarkup([[KeyboardButton("⏭ Пропустить")]], resize_keyboard=True)


def positions_keyboard(symbols):
    rows = [[KeyboardButton(f"❌ Закрыть {s}")] for s in symbols]
    rows.append([KeyboardButton("🔄 Обновить позиции")])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)
