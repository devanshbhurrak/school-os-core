"""Provider-neutral AI adapter boundary.

Domain services depend only on the ``AIProvider`` protocol. The default adapter
is a generic HTTP chat-completions client driven by environment settings. If no
credentials are configured, ``NullProvider`` is used and features fall back to
deterministic summaries without making any external call.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Protocol

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class AIProviderError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class AIProvider(Protocol):
    name: str
    model: str

    def is_configured(self) -> bool: ...

    async def generate(
        self, *, system_prompt: str, user_prompt: str, max_tokens: int
    ) -> str: ...


class NullProvider:
    name = "disabled"
    model = ""

    def is_configured(self) -> bool:
        return False

    async def generate(
        self, *, system_prompt: str, user_prompt: str, max_tokens: int
    ) -> str:
        raise AIProviderError("AI provider is not configured")


class HttpAIProvider:
    """A generic chat-completions style HTTP adapter.

    The request contract is deliberately small: POST JSON with a model name and
    system/user messages. Provider-specific behaviour stays behind this class.
    """

    def __init__(
        self,
        *,
        url: str,
        api_key: str,
        model: str,
        name: str = "http_compatible",
        timeout: float = 15.0,
        max_retries: int = 1,
        transport: httpx.AsyncBaseTransport | None = None,
        retry_delay: float = 0.25,
    ) -> None:
        self.name = name
        self.model = model
        self._url = url
        self._api_key = api_key
        self._timeout = timeout
        self._max_retries = max(0, max_retries)
        self._transport = transport
        self._retry_delay = retry_delay

    def is_configured(self) -> bool:
        return bool(self._url and self._api_key)

    def _payload(self, system_prompt: str, user_prompt: str, max_tokens: int) -> dict[str, Any]:
        return {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "max_tokens": max_tokens,
            "temperature": 0,
        }

    async def generate(
        self, *, system_prompt: str, user_prompt: str, max_tokens: int
    ) -> str:
        if not self.is_configured():
            raise AIProviderError("AI provider is not configured")
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = self._payload(system_prompt, user_prompt, max_tokens)
        last_error: AIProviderError | None = None
        for attempt in range(self._max_retries + 1):
            try:
                async with httpx.AsyncClient(
                    timeout=self._timeout, transport=self._transport
                ) as client:
                    resp = await client.post(self._url, json=payload, headers=headers)
            except httpx.TimeoutException:
                last_error = AIProviderError("AI provider timed out")
                last_error.status_code = 504
            except httpx.HTTPError as exc:
                last_error = AIProviderError(
                    f"AI provider request failed: {type(exc).__name__}"
                )
            else:
                if resp.status_code >= 500 or resp.status_code == 429:
                    last_error = AIProviderError(
                        f"AI provider returned HTTP {resp.status_code}",
                        status_code=resp.status_code,
                    )
                elif resp.status_code >= 400:
                    raise AIProviderError(
                        f"AI provider rejected the request (HTTP {resp.status_code})",
                        status_code=resp.status_code,
                    )
                else:
                    try:
                        data = resp.json()
                        content = data["choices"][0]["message"]["content"]
                    except (ValueError, KeyError, IndexError, TypeError) as exc:
                        raise AIProviderError("AI provider returned a malformed response") from exc
                    if not isinstance(content, str):
                        raise AIProviderError("AI provider returned a non-text response")
                    return content

            if attempt < self._max_retries:
                if self._retry_delay > 0:
                    await asyncio.sleep(self._retry_delay)
                logger.info("ai_provider_retry", extra={"provider": self.name, "attempt": attempt + 1})
        assert last_error is not None
        raise last_error


def get_provider() -> AIProvider:
    settings = get_settings()
    if settings.ai_provider_configured and settings.ai_provider_url:
        return HttpAIProvider(
            url=settings.ai_provider_url,
            api_key=settings.ai_provider_api_key,
            model=settings.ai_provider_model,
            name=settings.ai_provider_name,
            timeout=settings.ai_provider_timeout_seconds,
            max_retries=settings.ai_max_retries,
        )
    return NullProvider()


def provider_info(provider: AIProvider | None = None) -> dict[str, Any]:
    settings = get_settings()
    active = provider or get_provider()
    configured = active.is_configured()
    return {
        "provider_configured": configured,
        "provider_name": active.name if configured else "disabled",
        "model": active.model if configured else None,
        "timeout_seconds": settings.ai_provider_timeout_seconds,
        "max_retries": settings.ai_max_retries,
        "max_output_tokens": settings.ai_max_output_tokens,
        "daily_request_limit_per_school": settings.ai_daily_request_limit_per_school,
        "fallback_behavior": "DETERMINISTIC_FALLBACK",
    }
