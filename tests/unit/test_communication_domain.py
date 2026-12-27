"""Unit tests for communication domain helpers/providers."""
from __future__ import annotations

import asyncio

import httpx
import pytest

from app.workers.delivery_worker import _backoff
from app.workers.providers import (
    EmailProvider,
    OutboundMessage,
    ProviderError,
    SmsProvider,
)


def _message() -> OutboundMessage:
    return OutboundMessage(
        delivery_id="D1",
        to="parent@example.test",
        title="School closed",
        body="Closed tomorrow",
        idempotency_key="ANNOUNCEMENT_PUBLISHED:E1:U1:EMAIL",
        organization_id="ORG1",
        school_id="SCH1",
        notification_type="ANNOUNCEMENT",
    )


def test_backoff_is_exponential_and_capped():
    first = _backoff(1, 30)
    second = _backoff(2, 30)
    third = _backoff(3, 30)
    assert first.total_seconds() == 30
    assert second.total_seconds() == 60
    assert third.total_seconds() == 120
    assert _backoff(20, 30).total_seconds() == 3600


def test_email_provider_sends_with_idempotency_key():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["idempotency"] = request.headers.get("idempotency-key")
        return httpx.Response(200, json={"id": "msg_123"})

    provider = EmailProvider(
        url="https://mail.provider.test/send",
        api_key="test-key",
        from_address="school@test.local",
        transport=httpx.MockTransport(handler),
    )
    result = asyncio.run(provider.send(_message()))
    assert result.message_id == "msg_123"
    assert result.http_status == 200
    assert captured["idempotency"] == "ANNOUNCEMENT_PUBLISHED:E1:U1:EMAIL"
    assert captured["auth"] == "Bearer test-key"


def test_email_provider_raises_on_server_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "down"})

    provider = EmailProvider(
        url="https://mail.provider.test/send",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ProviderError) as exc_info:
        asyncio.run(provider.send(_message()))
    assert exc_info.value.status_code == 503


def test_email_provider_times_out():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    provider = EmailProvider(
        url="https://mail.provider.test/send",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ProviderError, match="timed out"):
        asyncio.run(provider.send(_message()))


def test_unconfigured_provider_reports_not_configured():
    provider = SmsProvider(url=None, api_key="")
    assert provider.is_configured() is False
    with pytest.raises(ProviderError, match="not configured"):
        asyncio.run(provider.send(_message()))


def test_sms_provider_sends_payload():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = request.read().decode()
        return httpx.Response(202, json={"message_id": "sms_9"})

    provider = SmsProvider(
        url="https://sms.provider.test/send",
        api_key="sms-key",
        sender_id="SCHOOL",
        transport=httpx.MockTransport(handler),
    )
    result = asyncio.run(provider.send(_message()))
    assert result.message_id == "sms_9"
    assert result.http_status == 202
    assert "SCHOOL" in captured["payload"]
