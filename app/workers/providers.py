"""Notification channel providers — provider-neutral HTTP adapters.

External providers are configured through environment settings. If credentials
are absent, the channel reports `is_configured() == False`: the delivery worker
marks the message SKIPPED and no provider call is attempted. No secrets are
logged.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import get_settings


@dataclass(slots=True)
class DeliveryResult:
    provider_name: str
    message_id: str | None = None
    http_status: int | None = None


class ProviderError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(slots=True)
class OutboundMessage:
    delivery_id: str
    to: str
    title: str
    body: str | None
    idempotency_key: str
    organization_id: str
    school_id: str | None
    notification_type: str


class EmailProvider:
    name = "email"
    channel = "EMAIL"

    def __init__(
        self,
        *,
        url: str | None = None,
        api_key: str | None = None,
        from_address: str | None = None,
        timeout: float | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        settings = get_settings()
        self._url = url if url is not None else settings.email_provider_url
        self._api_key = api_key if api_key is not None else settings.email_provider_api_key
        self._from = from_address if from_address is not None else settings.email_from_address
        self._timeout = timeout if timeout is not None else settings.email_provider_timeout_seconds
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self._url and self._api_key)

    def _payload(self, message: OutboundMessage) -> dict[str, Any]:
        return {
            "to": message.to,
            "from": self._from,
            "subject": message.title,
            "text": message.body or message.title,
            "idempotency_key": message.idempotency_key,
            "metadata": {
                "organization_id": message.organization_id,
                "school_id": message.school_id,
                "notification_type": message.notification_type,
            },
        }

    async def send(self, message: OutboundMessage) -> DeliveryResult:
        if not self.is_configured():
            raise ProviderError("Email provider is not configured")
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Idempotency-Key": message.idempotency_key,
        }
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                resp = await client.post(self._url, json=self._payload(message), headers=headers)
        except httpx.TimeoutException as exc:
            raise ProviderError("Email provider timed out") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Email provider request failed: {type(exc).__name__}") from exc
        if resp.status_code >= 400:
            raise ProviderError(
                f"Email provider returned HTTP {resp.status_code}",
                status_code=resp.status_code,
            )
        message_id = None
        try:
            data = resp.json()
            if isinstance(data, dict):
                message_id = data.get("id") or data.get("message_id")
        except ValueError:
            pass
        return DeliveryResult(
            provider_name=self.name,
            message_id=str(message_id) if message_id else None,
            http_status=resp.status_code,
        )


class SmsProvider:
    name = "sms"
    channel = "SMS"

    def __init__(
        self,
        *,
        url: str | None = None,
        api_key: str | None = None,
        sender_id: str | None = None,
        timeout: float | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        settings = get_settings()
        self._url = url if url is not None else settings.sms_provider_url
        self._api_key = api_key if api_key is not None else settings.sms_provider_api_key
        self._sender = sender_id if sender_id is not None else settings.sms_sender_id
        self._timeout = timeout if timeout is not None else settings.sms_provider_timeout_seconds
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self._url and self._api_key)

    def _payload(self, message: OutboundMessage) -> dict[str, Any]:
        text = message.body or message.title
        return {
            "to": message.to,
            "from": self._sender,
            "message": f"{message.title}: {text}"[:640],
            "idempotency_key": message.idempotency_key,
        }

    async def send(self, message: OutboundMessage) -> DeliveryResult:
        if not self.is_configured():
            raise ProviderError("SMS provider is not configured")
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Idempotency-Key": message.idempotency_key,
        }
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                resp = await client.post(self._url, json=self._payload(message), headers=headers)
        except httpx.TimeoutException as exc:
            raise ProviderError("SMS provider timed out") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"SMS provider request failed: {type(exc).__name__}") from exc
        if resp.status_code >= 400:
            raise ProviderError(
                f"SMS provider returned HTTP {resp.status_code}",
                status_code=resp.status_code,
            )
        message_id = None
        try:
            data = resp.json()
            if isinstance(data, dict):
                message_id = data.get("id") or data.get("message_id")
        except ValueError:
            pass
        return DeliveryResult(
            provider_name=self.name,
            message_id=str(message_id) if message_id else None,
            http_status=resp.status_code,
        )


def default_providers() -> dict[str, Any]:
    return {
        "EMAIL": EmailProvider(),
        "SMS": SmsProvider(),
    }
