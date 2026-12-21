from abc import ABC, abstractmethod
from contextvars import ContextVar
from typing import AsyncGenerator

reported_tokens: ContextVar[int | None] = ContextVar("reported_llm_tokens", default=None)


class ProviderUnavailable(RuntimeError):
    """The adapter could not initialize its provider connection."""


class LLMProvider(ABC):
    @abstractmethod
    async def generate(self, prompt: str, max_tokens: int = 1024, *, system: str = "", json_object: bool = False) -> str:
        pass

    @abstractmethod
    async def stream(self, prompt: str, max_tokens: int = 1024, *, system: str = "") -> AsyncGenerator[str, None]:
        pass
