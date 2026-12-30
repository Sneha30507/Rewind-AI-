"""Chat-model providers for the AI Assistant. Keys come from backend settings only."""

from dataclasses import dataclass

import httpx

from app.core.config import Settings

DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-5", "openai": "gpt-4o-mini"}


class LLMError(Exception):
    """The model call failed. The message is safe to show to the user (never contains keys)."""


@dataclass
class ChatMessage:
    role: str  # "user" | "assistant"
    content: str


class LLMClient:
    provider = "none"
    model = ""

    def generate(self, system: str, messages: list[ChatMessage], max_tokens: int = 1024) -> str:
        raise NotImplementedError


class AnthropicClient(LLMClient):
    provider = "anthropic"

    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self._key = settings.anthropic_api_key
        self.model = settings.llm_model or DEFAULT_MODELS["anthropic"]
        self._timeout = settings.llm_timeout_seconds
        self._transport = transport

    def generate(self, system: str, messages: list[ChatMessage], max_tokens: int = 1024) -> str:
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                resp = client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": self._key,
                        "anthropic-version": "2023-06-01",
                        "content-type": "application/json",
                    },
                    json={
                        "model": self.model,
                        "max_tokens": max_tokens,
                        "system": system,
                        "messages": [{"role": m.role, "content": m.content} for m in messages],
                    },
                )
            if resp.status_code != 200:
                raise LLMError(f"The AI provider returned an error (HTTP {resp.status_code}). Check the model name and API key.")
            blocks = resp.json()["content"]
            text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
        except httpx.HTTPError as exc:
            raise LLMError("Could not reach the AI provider.") from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise LLMError("The AI provider returned an unexpected response.") from exc
        if not text:
            raise LLMError("The AI provider returned an empty answer.")
        return text


class OpenAIClient(LLMClient):
    provider = "openai"

    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self._key = settings.openai_api_key
        self._url = settings.openai_base_url.rstrip("/") + "/chat/completions"
        self.model = settings.llm_model or DEFAULT_MODELS["openai"]
        self._timeout = settings.llm_timeout_seconds
        self._transport = transport

    def generate(self, system: str, messages: list[ChatMessage], max_tokens: int = 1024) -> str:
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                resp = client.post(
                    self._url,
                    headers={"Authorization": f"Bearer {self._key}"},
                    json={
                        "model": self.model,
                        "max_tokens": max_tokens,
                        "messages": [{"role": "system", "content": system}]
                        + [{"role": m.role, "content": m.content} for m in messages],
                    },
                )
            if resp.status_code != 200:
                raise LLMError(f"The AI provider returned an error (HTTP {resp.status_code}). Check the model name and API key.")
            text = (resp.json()["choices"][0]["message"]["content"] or "").strip()
        except httpx.HTTPError as exc:
            raise LLMError("Could not reach the AI provider.") from exc
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMError("The AI provider returned an unexpected response.") from exc
        if not text:
            raise LLMError("The AI provider returned an empty answer.")
        return text


def llm_is_configured(settings: Settings) -> bool:
    if settings.llm_provider == "anthropic":
        return bool(settings.anthropic_api_key)
    if settings.llm_provider == "openai":
        return bool(settings.openai_api_key)
    return False


def get_llm_client(settings: Settings) -> LLMClient | None:
    """None when no provider is configured. Tests replace this function with a fake."""
    if not llm_is_configured(settings):
        return None
    return AnthropicClient(settings) if settings.llm_provider == "anthropic" else OpenAIClient(settings)
