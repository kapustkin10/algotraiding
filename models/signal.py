import re
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Signal:
    """Структурированный торговый сигнал, разобранный из ответа нейросети."""

    direction: str = "WAIT"  # LONG / SHORT / WAIT
    overview: str = ""

    entry: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit_1: Optional[float] = None
    take_profit_2: Optional[float] = None
    take_profit_3: Optional[float] = None

    rationale: str = ""

    position_action: Optional[str] = None       # Держать / Фиксировать частично / Закрыть полностью / Добавиться
    position_new_stop_loss: Optional[float] = None
    position_new_target: Optional[float] = None

    liquidity: Optional[str] = None              # высокая / средняя / низкая
    recommended_position_size: Optional[float] = None
    max_leverage: Optional[float] = None

    raw_response: str = field(default="", repr=False)

    @property
    def is_actionable(self) -> bool:
        """LONG/SHORT с проставленными входом и стопом — можно передавать дальше в трейдера."""
        return self.direction in ("LONG", "SHORT") and self.entry is not None and self.stop_loss is not None


def _num(text: Optional[str]) -> Optional[float]:
    """'65 200,50' / '65200.50' -> 65200.5. None, если ничего не нашли."""
    if not text:
        return None
    cleaned = text.strip().replace(" ", "").replace(",", ".")
    match = re.search(r"-?\d+(?:\.\d+)?", cleaned)
    return float(match.group()) if match else None


def _search(pattern: str, text: str) -> Optional[str]:
    m = re.search(pattern, text, re.IGNORECASE | re.UNICODE | re.MULTILINE)
    return m.group(1).strip() if m else None


def _label_num(text: str, labels: list[str]) -> Optional[float]:
    # Accept normal text, Markdown bold, optional colon, brackets and English
    # labels. Models occasionally vary formatting even when the semantic field
    # is present.
    label = "(?:" + "|".join(labels) + ")"
    # Accept normal text plus common Markdown/em-dash separators.
    pattern = rf"(?:[*_]+)?{label}(?:[*_]+)?\s*(?:[:=–—-]\s*)?(?:[*_]+)?(?:\[\s*)?(-?\d+(?:[\.,]\d+)?)(?:\s*\])?(?:[*_]+)?"
    return _num(_search(pattern, text))


def _section(start_pattern: str, end_pattern: Optional[str], text: str) -> str:
    """Текст между двумя заголовками разделов (или до конца текста, если end_pattern не найден)."""
    start_m = re.search(start_pattern, text, re.IGNORECASE | re.UNICODE)
    if not start_m:
        return ""
    start = start_m.end()
    end = len(text)
    if end_pattern:
        end_m = re.search(end_pattern, text[start:], re.IGNORECASE | re.UNICODE)
        if end_m:
            end = start + end_m.start()
    return text[start:end].strip()


def parse_signal_response(response_text: str) -> Signal:
    """
    Разбирает текстовый ответ DeepSeek (формат из системного промпта в deepseek_analyzer.py)
    в объект Signal. Best-effort: модель не всегда идеально держит формат, поэтому
    все поля кроме direction — Optional, и отсутствие значения не считается ошибкой.
    """
    text = response_text or ""

    direction_raw = _search(
        r"(?:[*_`#]+\s*)?2\.\s*(?:[*_`#]+\s*)?СИГНАЛ(?:[*_`#]+)?\s*\n\s*([A-ZА-Я]+)",
        text,
    )
    if not direction_raw:
        # fallback: ищем отдельно стоящее LONG/SHORT/WAIT где угодно в тексте
        direction_raw = _search(r"\b(LONG|SHORT|WAIT)\b", text)
    direction = (direction_raw or "WAIT").upper()
    if direction not in ("LONG", "SHORT", "WAIT"):
        direction = "WAIT"

    overview = _section(r"(?:[*_`#]+\s*)?1\.\s*(?:[*_`#]+\s*)?ОБЩАЯ КАРТИНА", r"(?:[*_`#]+\s*)?2\.\s*(?:[*_`#]+\s*)?СИГНАЛ", text)
    # Конец обоснования — ближайший из разделов 5 или 6.
    rationale = _section(r"(?:[*_`#]+\s*)?4\.\s*(?:[*_`#]+\s*)?ОБОСНОВАНИЕ", r"(?:[*_`#]+\s*)?(?:5\.\s*ДЕЙСТВИЕ|6\.\s*ДОПОЛНИТЕЛЬНЫЙ)", text)

    entry = _label_num(text, [r"Вход", r"Entry"])
    stop_loss = _label_num(text, [r"Стоп[- ]?лосс", r"Stop[- ]?loss", r"SL"])
    tp1 = _label_num(text, [r"Тейк[- ]?профит\s*(?:№\s*)?1", r"TP\s*1", r"TP1"])
    tp2 = _label_num(text, [r"Тейк[- ]?профит\s*(?:№\s*)?2", r"TP\s*2", r"TP2"])
    tp3 = _label_num(text, [r"Тейк[- ]?профит\s*(?:№\s*)?3", r"TP\s*3", r"TP3"])

    position_section = _section(r"(?:[*_`#]+\s*)?5\.\s*(?:[*_`#]+\s*)?ДЕЙСТВИЕ С ПОЗИЦИЕЙ", r"(?:[*_`#]+\s*)?6\.\s*ДОПОЛНИТЕЛЬНЫЙ", text)
    position_action = None
    if position_section:
        action_m = re.search(
            r"(Держать|Фиксировать частично|Закрыть полностью|Добавиться)",
            position_section, re.IGNORECASE
        )
        position_action = action_m.group(1) if action_m else None
    position_new_sl = _num(_search(r"Нов(?:ый|ая) стоп-лосс(?:[*_]+)?\s*[:=–—-]\s*([\d.,\s]+)", text))
    position_new_target = _num(_search(r"Нов(?:ая|ый) цель(?:[*_]+)?\s*[:=–—-]\s*([\d.,\s]+)", text))

    liquidity = _search(r"(?:[*_]+)?Оценка ликвидности(?:[*_]+)?\s*[:=–—-]?\s*(высокая|средняя|низкая)", text)
    recommended_size = _num(_search(r"Рекомендуемый размер позиции[:\s\[]*([\d.,\s]+)", text))
    max_leverage = _num(_search(r"Максимальное рекомендуемое плечо:\s*([\d.,\s]+)", text))

    return Signal(
        direction=direction,
        overview=overview,
        entry=entry,
        stop_loss=stop_loss,
        take_profit_1=tp1,
        take_profit_2=tp2,
        take_profit_3=tp3,
        rationale=rationale,
        position_action=position_action,
        position_new_stop_loss=position_new_sl,
        position_new_target=position_new_target,
        liquidity=liquidity,
        recommended_position_size=recommended_size,
        max_leverage=max_leverage,
        raw_response=text,
    )