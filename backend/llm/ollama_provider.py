import json
from typing import AsyncGenerator

import httpx

from backend.core.config import get_settings
from backend.llm.base import LLMProvider, reported_tokens


class OllamaProvider(LLMProvider):
    def __init__(self, model_name: str = "llama3.1:8b", base_url: str | None = None):
        settings = get_settings()
        self.model_name = model_name
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")

    async def generate(self, prompt: str, max_tokens: int = 1024, *, system: str = "", json_object: bool = False) -> str:
        url = f"{self.base_url}/api/generate"
        payload = {
            "model": self.model_name,
            "prompt": prompt,
            "stream": False,
            "options": {
                "num_predict": max_tokens
            }
        }

        if system:
            payload["system"] = system
        if json_object:
            payload["format"] = "json"
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(url, json=payload)
                response.raise_for_status()
                data = response.json()
                if "prompt_eval_count" in data and "eval_count" in data:
                    reported_tokens.set(data["prompt_eval_count"] + data["eval_count"])
                return data.get("response", "")
        except Exception as e:
            print(f"[OLLAMA PROVIDER ERROR] generate() failed — is Ollama running at {self.base_url}? {e}")
            raise

    async def stream(self, prompt: str, max_tokens: int = 1024, *, system: str = "") -> AsyncGenerator[str, None]:
        url = f"{self.base_url}/api/generate"
        payload = {
            "model": self.model_name,
            "prompt": prompt,
            "stream": True,
            "options": {
                "num_predict": max_tokens
            }
        }

        if system:
            payload["system"] = system
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                async with client.stream("POST", url, json=payload) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            chunk_data = json.loads(line)
                            if "prompt_eval_count" in chunk_data and "eval_count" in chunk_data:
                                reported_tokens.set(chunk_data["prompt_eval_count"] + chunk_data["eval_count"])
                            content = chunk_data.get("response", "")
                            if content:
                                yield content
                        except json.JSONDecodeError:
                            continue
        except Exception as e:
            print(f"[OLLAMA PROVIDER ERROR] stream() failed — is Ollama running at {self.base_url}? {e}")
            raise
