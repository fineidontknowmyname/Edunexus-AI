import asyncio
import logging
import math
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import aclosing, contextmanager
from groq import RateLimitError

from backend.core.config import get_settings
from backend.llm.base import LLMProvider, reported_tokens
from backend.llm.groq_provider import GroqProvider
from backend.llm.ollama_provider import OllamaProvider

logger = logging.getLogger(__name__)


class ModelCapacityError(RuntimeError):
    def __init__(self, retry_after: int = 10) -> None:
        self.retry_after = retry_after
        super().__init__(f"Tutor capacity is temporarily full. Try again in about {retry_after} seconds.")


class _BudgetedProvider(LLMProvider):
    def __init__(self, pool: "ModelPool", index: int, task: str) -> None:
        self.pool = pool
        self.index = index
        self.task = task
        self.provider = pool.providers[index]

    async def generate(self, prompt: str, max_tokens: int = 1024, *, system: str = "", json_object: bool = False) -> str:
        with self.pool.reserve(self.index, self.task, prompt, system, max_tokens):
            async with asyncio.timeout(self.pool.timeout):
                return await self.provider.generate(prompt, max_tokens, system=system, json_object=json_object)

    async def stream(self, prompt: str, max_tokens: int = 1024, *, system: str = "") -> AsyncIterator[str]:
        with self.pool.reserve(self.index, self.task, prompt, system, max_tokens):
            async with asyncio.timeout(self.pool.timeout):
                async with aclosing(self.provider.stream(prompt, max_tokens, system=system)) as stream:
                    async for token in stream:
                        yield token


class ModelPool:
    def __init__(self) -> None:
        settings = get_settings()
        self._lock = threading.Lock()
        self.timeout = settings.llm_timeout_seconds
        self.max_concurrent = settings.llm_max_concurrent
        self.in_flight = 0
        self.providers: list[LLMProvider]
        self.limits: list[int | None]
        if settings.is_production or settings.llm_provider.lower() == "groq":
            self.providers = [
                GroqProvider(model_name=settings.groq_primary_model),
                GroqProvider(model_name=settings.groq_secondary_model, reasoning="medium"),
            ]
            self.limits = [settings.groq_primary_tpm, settings.groq_secondary_tpm]
        else:
            self.providers = [OllamaProvider()]
            self.limits = [None]
        self.usage = [0] * len(self.providers)
        self.reserved = [0] * len(self.providers)
        self.window_started = [time.monotonic()] * len(self.providers)
        self.blocked_until = [0.0] * len(self.providers)

    def get_provider(self, task: str = "tutor") -> tuple[LLMProvider, int]:
        index = int(len(self.providers) > 1 and task in {"assessment_draft", "complex_tutor"})
        return _BudgetedProvider(self, index, task), index

    def _roll_window(self, index: int, now: float) -> None:
        if now - self.window_started[index] >= 60:
            self.window_started[index] = now
            self.usage[index] = 0

    @contextmanager
    def reserve(self, index: int, task: str, prompt: str, system: str, max_tokens: int) -> Iterator[None]:
        estimate = max(1, (len(prompt.encode()) + len(system.encode())) // 3) + max_tokens + 25
        start = time.monotonic()
        with self._lock:
            self._roll_window(index, start)
            if self.blocked_until[index] > start:
                raise ModelCapacityError(math.ceil(self.blocked_until[index] - start))
            limit = self.limits[index]
            if self.in_flight >= self.max_concurrent:
                raise ModelCapacityError()
            if limit is not None and self.usage[index] + self.reserved[index] + estimate > limit:
                raise ModelCapacityError(max(1, math.ceil(self.window_started[index] + 60 - start)))
            self.in_flight += 1
            self.reserved[index] += estimate

        token_context = reported_tokens.set(None)
        try:
            yield
        except RateLimitError as exc:
            try:
                wait = float(exc.response.headers.get("Retry-After", "30"))
            except ValueError:
                wait = 30
            retry_after = max(1, math.ceil(wait)) if math.isfinite(wait) else 30
            with self._lock:
                self.blocked_until[index] = max(self.blocked_until[index], time.monotonic() + retry_after)
            raise ModelCapacityError(retry_after) from exc
        finally:
            actual = reported_tokens.get()
            reported_tokens.reset(token_context)
            finished = time.monotonic()
            with self._lock:
                self._roll_window(index, finished)
                self.in_flight -= 1
                self.reserved[index] -= estimate
                self.usage[index] += actual if actual is not None else estimate
            logger.info("Model task=%s route=%d tokens=%s reserved=%d elapsed_ms=%.0f",
                        task, index, actual, estimate, (finished - start) * 1000)


model_pool = ModelPool()
