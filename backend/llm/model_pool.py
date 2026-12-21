import asyncio
import logging
import math
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Iterator
from contextlib import aclosing, contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx
from groq import APIConnectionError, APIStatusError

from backend.core.config import get_settings
from backend.llm.base import LLMProvider, ProviderUnavailable, reported_tokens
from backend.llm.groq_provider import GroqProvider
from backend.llm.ollama_provider import OllamaProvider

logger = logging.getLogger(__name__)


class ModelCapacityError(RuntimeError):
    def __init__(self, retry_after: float = 1) -> None:
        self.retry_after = retry_after
        self.retry_after_seconds = max(1, math.ceil(retry_after))
        super().__init__(f"AI capacity is temporarily unavailable. Try again in about {self.retry_after_seconds} seconds.")


def _provider_cooldown(error: Exception) -> float | None:
    if isinstance(error, ProviderUnavailable):
        return 120
    if isinstance(error, (APIStatusError, httpx.HTTPStatusError)):
        status = error.response.status_code
        if status != 429 and status < 500:
            return 120 if status in {401, 403, 404} else None
        header = error.response.headers.get("Retry-After")
        if header:
            try:
                delay = float(header)
            except ValueError:
                try:
                    delay = (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds()
                except (TypeError, ValueError, OverflowError):
                    delay = 30
            if math.isfinite(delay):
                return max(1, delay)
        return 30 if status == 429 else 5
    if isinstance(error, (APIConnectionError, httpx.TransportError, TimeoutError)):
        return 5
    return None


class _BudgetedProvider(LLMProvider):
    def __init__(self, pool: "ModelPool", index: int, task: str) -> None:
        self.pool = pool
        self.index = index
        self.task = task
        self.last_model_index = index

    async def _routes(self, estimate: int) -> AsyncIterator[int]:
        deadline = time.monotonic() + self.pool.wait_seconds
        routes = [self.index, *(i for i in range(len(self.pool.providers)) if i != self.index)]
        if not any(self.pool.limits[i] is None or estimate <= self.pool.limits[i] for i in routes):
            raise ValueError("This AI request exceeds the configured per-minute token budget. Use a shorter source or fewer questions.")
        routes = [i for i in routes if self.pool.limits[i] is None or estimate <= self.pool.limits[i]]
        while True:
            waits = []
            for index in routes:
                try:
                    yield index
                except ModelCapacityError as exc:
                    waits.append(exc.retry_after)
            delay = min(waits)
            remaining = deadline - time.monotonic()
            if remaining < delay:
                raise ModelCapacityError(delay)
            await asyncio.sleep(max(0.05, delay))

    async def generate(self, prompt: str, max_tokens: int = 1024, *, system: str = "", json_object: bool = False) -> str:
        with self.pool.admit():
            async with aclosing(self._routes(self.pool.estimate(prompt, system, max_tokens))) as routes:
                index = await anext(routes)
                while True:
                    try:
                        with self.pool.reserve(index, self.task, prompt, system, max_tokens):
                            async with asyncio.timeout(self.pool.timeout):
                                output = await self.pool.providers[index].generate(prompt, max_tokens, system=system, json_object=json_object)
                                if not output.strip():
                                    raise TimeoutError("The AI provider returned no answer.")
                        self.last_model_index = index
                        return output
                    except ModelCapacityError as exc:
                        index = await routes.athrow(exc)

    async def stream(self, prompt: str, max_tokens: int = 1024, *, system: str = "") -> AsyncIterator[str]:
        with self.pool.admit():
            async with aclosing(self._routes(self.pool.estimate(prompt, system, max_tokens))) as routes:
                index = await anext(routes)
                while True:
                    emitted = False
                    try:
                        with self.pool.reserve(index, self.task, prompt, system, max_tokens):
                            async with asyncio.timeout(self.pool.timeout):
                                async with aclosing(self.pool.providers[index].stream(prompt, max_tokens, system=system)) as stream:
                                    async for token in stream:
                                        if token:
                                            emitted = True
                                            yield token
                                if not emitted:
                                    raise TimeoutError("The AI provider returned no answer.")
                        self.last_model_index = index
                        return
                    except ModelCapacityError as exc:
                        if emitted:
                            raise
                        index = await routes.athrow(exc)


class ModelPool:
    def __init__(self) -> None:
        settings = get_settings()
        self._lock = threading.Lock()
        self.timeout = settings.llm_timeout_seconds
        self.wait_seconds = settings.llm_capacity_wait_seconds
        self.max_concurrent = settings.llm_max_concurrent
        self.in_flight = 0
        self.pending = 0
        self.providers: list[LLMProvider]
        self.limits: list[int | None]
        if settings.llm_provider.lower() == "groq":
            self.providers = []
            self.limits = []
            if settings.groq_api_key or not settings.llm_ollama_fallback_model:
                self.providers.append(GroqProvider(model_name=settings.groq_primary_model))
                self.limits.append(settings.groq_primary_tpm)
                if settings.groq_secondary_model != settings.groq_primary_model:
                    self.providers.append(GroqProvider(model_name=settings.groq_secondary_model))
                    self.limits.append(settings.groq_secondary_tpm)
            self.preferred_assessment = int(len(self.providers) > 1)
            if settings.llm_ollama_fallback_model:
                self.providers.append(OllamaProvider(model_name=settings.llm_ollama_fallback_model))
                self.limits.append(None)
        else:
            self.providers = [OllamaProvider()]
            self.limits = [None]
            self.preferred_assessment = 0
        self.usage = [0] * len(self.providers)
        self.reserved = [0] * len(self.providers)
        self.history: list[deque[tuple[float, int]]] = [deque() for _ in self.providers]
        self.blocked_until = [0.0] * len(self.providers)

    def get_provider(self, task: str = "tutor") -> tuple[LLMProvider, int]:
        index = self.preferred_assessment if task == "complex_tutor" else 0
        return _BudgetedProvider(self, index, task), index

    def _roll_window(self, index: int, now: float) -> None:
        history = self.history[index]
        while history and now - history[0][0] >= 60:
            self.usage[index] -= history.popleft()[1]

    @staticmethod
    def estimate(prompt: str, system: str, max_tokens: int) -> int:
        return max(1, (len(prompt.encode()) + len(system.encode()) + 2) // 3) + max_tokens + 25

    @contextmanager
    def admit(self) -> Iterator[None]:
        with self._lock:
            if self.pending >= self.max_concurrent * 5:
                raise ModelCapacityError(5)
            self.pending += 1
        try:
            yield
        finally:
            with self._lock:
                self.pending -= 1

    @contextmanager
    def reserve(self, index: int, task: str, prompt: str, system: str, max_tokens: int) -> Iterator[None]:
        estimate = self.estimate(prompt, system, max_tokens)
        start = time.monotonic()
        with self._lock:
            self._roll_window(index, start)
            if self.blocked_until[index] > start:
                raise ModelCapacityError(self.blocked_until[index] - start)
            limit = self.limits[index]
            if self.in_flight >= self.max_concurrent:
                raise ModelCapacityError(0.25)
            if limit is not None and self.usage[index] + self.reserved[index] + estimate > limit:
                needed = self.usage[index] + self.reserved[index] + estimate - limit
                if self.reserved[index]:
                    raise ModelCapacityError(0.5)
                for timestamp, tokens in self.history[index]:
                    needed -= tokens
                    if needed <= 0:
                        raise ModelCapacityError(max(0.05, timestamp + 60 - start))
                raise ModelCapacityError(1)
            self.in_flight += 1
            self.reserved[index] += estimate

        token_context = reported_tokens.set(None)
        charge_estimate = True
        try:
            yield
        except Exception as exc:
            retry_after = _provider_cooldown(exc)
            if retry_after is None:
                raise
            if isinstance(exc, (APIStatusError, httpx.HTTPStatusError)) and exc.response.status_code < 500:
                charge_estimate = False
            if isinstance(exc, (httpx.ConnectError, ProviderUnavailable)):
                charge_estimate = False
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
                charged = actual if actual is not None else estimate if charge_estimate and self.limits[index] is not None else 0
                if charged:
                    self.usage[index] += charged
                    self.history[index].append((finished, charged))
            logger.info("Model task=%s route=%d tokens=%s reserved=%d elapsed_ms=%.0f",
                        task, index, actual, estimate, (finished - start) * 1000)


model_pool = ModelPool()
