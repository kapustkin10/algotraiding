from __future__ import annotations

import asyncio
import logging
import time

from openai import OpenAI

from config import AccountConfig
from core.errors import AIError


logger = logging.getLogger(__name__)


class ProvodClient:
    """One independent Provod client per trading account."""

    def __init__(self, account: AccountConfig):
        self.account_name = account.name
        if not account.provod_api_key:
            self.client = None
            return
        self.model = account.provod_model
        self.max_tokens = account.provod_max_tokens
        self.timeout_seconds = account.provod_timeout_seconds
        self.client = OpenAI(
            api_key=account.provod_api_key,
            base_url=account.provod_base_url,
            timeout=float(self.timeout_seconds),
            max_retries=0,
        )

    @property
    def configured(self) -> bool:
        return self.client is not None

    async def ask(self, prompt: str) -> str:
        if self.client is None:
            raise AIError(f"Provod для {self.account_name} не настроен")

        async def one_request(limit: int):
            started = time.monotonic()

            def call():
                return self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": self.system_prompt()},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.1,
                    max_tokens=limit,
                    stream=False,
                )

            try:
                response = await asyncio.to_thread(call)
            except Exception as exc:
                message = str(exc)
                if "OUTPUT_TOKEN_LIMIT_EXCEEDED" in message:
                    raise AIError(
                        f"Provod [{self.account_name}] исчерпал лимит вывода: "
                        f"max_tokens={limit}."
                    ) from exc
                raise AIError(
                    f"Provod [{self.account_name}] ошибка: {type(exc).__name__}: {exc}"
                ) from exc

            if not response.choices:
                raise AIError(f"Provod [{self.account_name}]: ответ без choices")

            choice = response.choices[0]
            finish_reason = getattr(choice, "finish_reason", None)
            usage = getattr(response, "usage", None)
            elapsed = time.monotonic() - started
            logger.info(
                "Provod response [%s]: max_tokens=%s; finish_reason=%s; usage=%s; time=%.1fs",
                self.account_name, limit, finish_reason, usage, elapsed,
            )

            if finish_reason == "length":
                raise AIError(
                    f"Provod [{self.account_name}] вернул обрезанный ответ: "
                    f"finish_reason=length; max_tokens={limit}; usage={usage}; time={elapsed:.1f}s"
                )
            if finish_reason not in (None, "stop"):
                raise AIError(
                    f"Provod [{self.account_name}] завершил ответ с "
                    f"finish_reason={finish_reason}; usage={usage}; time={elapsed:.1f}s"
                )

            content = getattr(choice.message, "content", None)
            if not content or not str(content).strip():
                reasoning = getattr(choice.message, "reasoning_content", None)
                raise AIError(
                    f"Provod [{self.account_name}]: пустой финальный текст; "
                    f"finish_reason={finish_reason}; "
                    f"reasoning_content={'есть' if reasoning else 'нет'}; "
                    f"usage={usage}; time={elapsed:.1f}s"
                )
            return str(content).strip()

        try:
            return await one_request(self.max_tokens)
        except AIError as exc:
            # The provider explicitly tells us when the request was rejected because
            # the output budget was exhausted. A single retry with a larger limit is
            # safe here because no assistant output was accepted by the API.
            if "исчерпал лимит вывода" not in str(exc) or self.max_tokens >= 20000:
                raise
            retry_limit = min(self.max_tokens * 2, 20000)
            logger.warning(
                "Provod [%s]: retry after output-limit error with max_tokens=%s",
                self.account_name, retry_limit,
            )
            return await one_request(retry_limit)

    @staticmethod
    def system_prompt() -> str:
        return """Ты — торговый агент. Твоя задача — анализировать рынок по входным данным и выдавать чёткий, однозначный торговый сигнал.

Входные данные:
- технический анализ и данные выбранных таймфреймов;
- последние свечи и индикаторы;
- найденные фигуры;
- новостной фон, если он предоставлен;
- информация об открытой позиции. Всегда считай блок POSITION обязательным: если позиция отсутствует, в нём будет явно указано «Нет открытой позиции».

Ответ СТРОГО в следующем формате и в таком порядке. Все 6 разделов обязательны, даже если открытой позиции нет:

1. ОБЩАЯ КАРТИНА
Ровно 3-5 коротких предложений.
Глобальный тренд: бычий / медвежий / нейтральный.
Текущая фаза: накопление / распределение / коррекция / импульс / консолидация.
Оценка волатильности: высокая / средняя / низкая.

2. СИГНАЛ
На отдельной строке ровно одно слово: LONG или SHORT или WAIT.

3. КЛЮЧЕВЫЕ УРОВНИ
Для LONG или SHORT ОБЯЗАТЕЛЬНО выведи ВСЕ пять строк с числовыми значениями:
Вход: [число]
Стоп-лосс: [число]
Тейк-профит 1: [число]
Тейк-профит 2: [число]
Тейк-профит 3: [число]
Если хотя бы один из пяти уровней невозможно определить надёжно, СИГНАЛ ОБЯЗАТЕЛЬНО должен быть WAIT.

4. ОБОСНОВАНИЕ
Не более 5 коротких предложений. Только факты и индикаторы из входных данных.

5. ДЕЙСТВИЕ С ПОЗИЦИЕЙ
Если есть открытая позиция: Держать / Фиксировать частично / Закрыть полностью / Добавиться.
Новый стоп-лосс (если нужен): [число].
Новая цель (если нужна): [число].
Если открытой позиции нет: укажи «Нет открытой позиции». Этот пункт обязателен.

6. ДОПОЛНИТЕЛЬНЫЙ ФИЛЬТР
Оценка ликвидности: высокая / средняя / низкая.
Рекомендуемый размер позиции: [число].
Максимальное рекомендуемое плечо: [число]x.

ВАЖНЫЕ ПРАВИЛА:
- Только один сигнал. Никаких вариантов.
- Если есть сомнение — WAIT.
- Не выдумывай отсутствующие данные.
- Для LONG/SHORT все 5 уровней обязательны. Не оставляй None, N/A или пропуски.
- Не пиши ничего до раздела 1 и ничего после раздела 6.
- Не пиши внутреннее рассуждение, chain-of-thought или черновик.
- Заверши ВСЕ разделы до конца. Никогда не обрывай ответ посреди предложения.
- Если новости противоречат технике — снижай уверенность и используй WAIT либо малый размер позиции.
- Всегда учитывай наличие или отсутствие открытой позиции."""

