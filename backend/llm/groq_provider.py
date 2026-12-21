from collections.abc import AsyncIterator
from functools import cached_property

from groq import AsyncGroq

from backend.core.config import get_settings
from backend.llm.base import LLMProvider, ProviderUnavailable, reported_tokens


class GroqProvider(LLMProvider):
    def __init__(self, api_key: str | None = None, model_name: str | None = None, reasoning: str = "low"):
        settings = get_settings()
        self.model_name = model_name or settings.groq_primary_model
        self.reasoning = reasoning
        self._api_key = api_key or settings.groq_api_key

    @cached_property
    def client(self) -> AsyncGroq:
        if not self._api_key:
            raise ProviderUnavailable("Groq API key is missing.")
        try:
            return AsyncGroq(api_key=self._api_key, max_retries=0)
        except ImportError as exc:
            raise ProviderUnavailable("Groq transport could not be initialized.") from exc

    def _options(self, prompt: str, system: str) -> dict:
        messages = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": prompt})
        options = {"model": self.model_name, "messages": messages}
        if self.model_name.startswith("openai/gpt-oss"):
            options.update(reasoning_effort=self.reasoning, include_reasoning=False)
        return options

    async def generate(self, prompt: str, max_tokens: int = 1024, *, system: str = "", json_object: bool = False) -> str:
        options = self._options(prompt, system)
        if json_object:
            options["response_format"] = {"type": "json_object"}
        response = await self.client.chat.completions.create(**options, max_tokens=max_tokens)
        if response.usage is not None:
            reported_tokens.set(response.usage.total_tokens)
        return response.choices[0].message.content or ""

    async def stream(self, prompt: str, max_tokens: int = 1024, *, system: str = "") -> AsyncIterator[str]:
        stream = await self.client.chat.completions.create(
            **self._options(prompt, system), max_tokens=max_tokens, stream=True,
        )
        async with stream:
            async for chunk in stream:
                usage = getattr(getattr(chunk, "x_groq", None), "usage", None)
                if usage is not None:
                    reported_tokens.set(usage.total_tokens)
                if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
