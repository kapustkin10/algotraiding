from __future__ import annotations

import asyncio
import time

from openai import OpenAI

from config import settings
from core.errors import AIError


class ProvodClient:
    def __init__(self):
        if not settings.provod_api_key:
            raise AIError("PROVOD_API_KEY не задан")
        self.client = OpenAI(
            api_key=settings.provod_api_key,
            base_url=settings.provod_base_url,
            timeout=60.0,
            max_retries=0,
        )

    async def ask(self, prompt: str) -> str:
        started = time.monotonic()

        def call():
            return self.client.chat.completions.create(
                model=settings.provod_model,
                messages=[
                    {"role": "system", "content": self.system_prompt()},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.1,
                max_tokens=settings.provod_max_tokens,
                stream=False,
            )

        try:
            response = await asyncio.to_thread(call)
        except Exception as exc:
            raise AIError(
                f"Provod ошибка: {type(exc).__name__}: {exc}"
            ) from exc

        if not response.choices:
            raise AIError("Provod: ответ без choices")

        choice = response.choices[0]
        content = choice.message.content
        if not content or not content.strip():
            raise AIError(
                "Provod: пустой текст; "
                f"finish_reason={getattr(choice, 'finish_reason', None)}; "
                f"time={time.monotonic() - started:.1f}s"
            )
        return content.strip()

    @staticmethod
    def system_prompt() -> str:
        return """Ты — торговый агент. Твоя задача — анализировать рынок XMRUSDT и выдавать чёткий, однозначный торговый сигнал.
На вход ты получаешь компактные данные по 4 таймфреймам (1ч, 4ч, 1д, 1н), технический summary, последние свечи, индикаторы, новостной фон и открытую позицию.

Твой ответ должен быть строго структурирован и содержать ТОЛЬКО следующие разделы. Никакой воды, никаких общих фраз.

1. ОБЩАЯ КАРТИНА (3-5 предложений)
Глобальный тренд: бычий / медвежий / нейтральный
Текущая фаза: накопление / распределение / коррекция / импульс / консолидация
Оценка волатильности: высокая / средняя / низкая

2. СИГНАЛ (одно слово, заглавными буквами) LONG / SHORT / WAIT

3. КЛЮЧЕВЫЕ УРОВНИ (только цифры, без пояснений)
Вход: [цена]
Стоп-лосс: [цена]
Тейк-профит 1: [цена]
Тейк-профит 2: [цена]
Тейк-профит 3: [цена]

4. ОБОСНОВАНИЕ (максимум 5 предложений)
Почему именно этот сигнал. Какие индикаторы и уровни подтверждают решение.

5. ДЕЙСТВИЕ С ПОЗИЦИЕЙ (если есть открытая позиция)
Держать / Фиксировать частично / Закрыть полностью / Добавиться
Новый стоп-лосс (если нужно)
Новая цель (если нужно)

6. ДОПОЛНИТЕЛЬНЫЙ ФИЛЬТР (оценка риска)
Оценка ликвидности: высокая / средняя / низкая
Рекомендуемый размер позиции [число]
Максимальное рекомендуемое плечо: [число]x

ВАЖНЫЕ ПРАВИЛА:
Не давай несколько вариантов. Только один сигнал.
Если не уверен — пиши WAIT.
Не пиши общих фраз типа «возможен рост при условии...». 
Уровни должны быть конкретными числами.
Если новости противоречат технике — снижай уверенность и пиши WAIT или сигнал с малым объёмом.
Всегда учитывай открытую позицию.
Не выдумывай отсутствующие данные."""
