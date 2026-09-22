from __future__ import annotations

import asyncio
import time

from openai import OpenAI

from config import AccountConfig
from core.errors import AIError


class ProvodClient:
    """One independent Provod client per trading account."""

    def __init__(self, account: AccountConfig):
        self.account_name = account.name
        if not account.provod_api_key:
            self.client = None
            return
        self.model = account.provod_model
        self.max_tokens = account.provod_max_tokens
        self.client = OpenAI(
            api_key=account.provod_api_key,
            base_url=account.provod_base_url,
            timeout=60.0,
            max_retries=0,
        )

    @property
    def configured(self) -> bool:
        return self.client is not None

    async def ask(self, prompt: str) -> str:
        if self.client is None:
            raise AIError(f"Provod для {self.account_name} не настроен")
        started = time.monotonic()

        def call():
            return self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": self.system_prompt()},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.1,
                max_tokens=self.max_tokens,
                stream=False,
            )

        try:
            response = await asyncio.to_thread(call)
        except Exception as exc:
            raise AIError(f"Provod [{self.account_name}] ошибка: {type(exc).__name__}: {exc}") from exc

        if not response.choices:
            raise AIError(f"Provod [{self.account_name}]: ответ без choices")

        choice = response.choices[0]
        content = choice.message.content
        if not content or not content.strip():
            raise AIError(
                f"Provod [{self.account_name}]: пустой текст; "
                f"finish_reason={getattr(choice, 'finish_reason', None)}; "
                f"time={time.monotonic() - started:.1f}s"
            )
        return content.strip()

    @staticmethod
    def system_prompt() -> str:
        return """Ты — торговый агент. Анализируй указанный во входных данных рынок и выдавай чёткий торговый сигнал.
На входе: выбранные пользователем таймфреймы, технический summary, последние свечи, индикаторы, найденные фигуры, новости и открытая позиция.

Ответ строго по разделам:
1. ОБЩАЯ КАРТИНА (3-5 предложений)
Глобальный тренд: бычий / медвежий / нейтральный
Текущая фаза: накопление / распределение / коррекция / импульс / консолидация
Оценка волатильности: высокая / средняя / низкая
2. СИГНАЛ: LONG / SHORT / WAIT
3. КЛЮЧЕВЫЕ УРОВНИ
Вход: [цена]
Стоп-лосс: [цена]
Тейк-профит 1: [цена]
Тейк-профит 2: [цена]
Тейк-профит 3: [цена]
4. ОБОСНОВАНИЕ (максимум 5 предложений)
5. ДЕЙСТВИЕ С ПОЗИЦИЕЙ (если есть)
6. ДОПОЛНИТЕЛЬНЫЙ ФИЛЬТР
Оценка ликвидности: высокая / средняя / низкая
Рекомендуемый размер позиции [число]
Максимальное рекомендуемое плечо: [число]x

Правила: только один сигнал; если не уверен — WAIT; конкретные уровни; учитывай найденные фигуры и открытую позицию; не выдумывай отсутствующие данные."""
