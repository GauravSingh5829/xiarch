"""Unit tests for GeminiLLMClient retry behavior and typed LLMError mapping."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from google.genai import errors as genai_errors

from auditor.llm.base import LLMError, LLMErrorKind
from auditor.llm.gemini import GeminiLLMClient


def _make_api_error(code: int, message: str = "api failure") -> genai_errors.APIError:
    return genai_errors.APIError(code, {"error": {"message": message}})


def _make_client_with_side_effects(
    side_effects: list[object], max_retries: int = 3
) -> tuple[GeminiLLMClient, MagicMock]:
    mock_sdk_client = MagicMock()
    mock_sdk_client.models.generate_content.side_effect = side_effects
    llm = GeminiLLMClient(
        api_key="test-key",
        model_name="gemini-2.5-flash",
        timeout_seconds=5.0,
        max_retries=max_retries,
        client=mock_sdk_client,
    )
    return llm, mock_sdk_client


def test_gemini_retries_429_and_5xx_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("time.sleep", lambda _: None)
    llm, sdk = _make_client_with_side_effects(
        [
            _make_api_error(429, "rate limit"),
            _make_api_error(503, "unavailable"),
            SimpleNamespace(text='{"ok": true}'),
        ],
        max_retries=3,
    )

    result = llm.generate("hello")

    assert result == '{"ok": true}'
    assert sdk.models.generate_content.call_count == 3


def test_gemini_retries_timeout_then_raises_typed_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("time.sleep", lambda _: None)
    llm, sdk = _make_client_with_side_effects(
        [TimeoutError("timed out"), TimeoutError("timed out")],
        max_retries=2,
    )

    with pytest.raises(LLMError) as exc_info:
        llm.generate("hello")

    assert exc_info.value.kind == LLMErrorKind.TIMEOUT
    assert sdk.models.generate_content.call_count == 2


@pytest.mark.parametrize(
    ("code", "expected_kind"),
    [
        (400, LLMErrorKind.BAD_REQUEST),
        (401, LLMErrorKind.AUTH),
        (403, LLMErrorKind.AUTH),
        (404, LLMErrorKind.BAD_REQUEST),
    ],
)
def test_gemini_does_not_retry_non_retryable_4xx(
    code: int, expected_kind: LLMErrorKind
) -> None:
    llm, sdk = _make_client_with_side_effects([_make_api_error(code)], max_retries=3)

    with pytest.raises(LLMError) as exc_info:
        llm.generate("hello")

    assert exc_info.value.kind == expected_kind
    assert exc_info.value.status_code == code
    assert sdk.models.generate_content.call_count == 1


def test_gemini_raises_empty_response_without_retrying() -> None:
    llm, sdk = _make_client_with_side_effects([SimpleNamespace(text="   ")], max_retries=3)

    with pytest.raises(LLMError) as exc_info:
        llm.generate("hello")

    assert exc_info.value.kind == LLMErrorKind.EMPTY_RESPONSE
    assert sdk.models.generate_content.call_count == 1


@pytest.mark.parametrize(
    "exc_factory",
    [
        lambda: httpx.ReadTimeout("read timed out"),
        lambda: httpx.ConnectError("connection failed"),
    ],
)
def test_gemini_retries_httpx_transport_and_timeout_errors(
    monkeypatch: pytest.MonkeyPatch, exc_factory
) -> None:
    monkeypatch.setattr("time.sleep", lambda _: None)
    llm, sdk = _make_client_with_side_effects([exc_factory(), exc_factory()], max_retries=2)

    with pytest.raises(LLMError) as exc_info:
        llm.generate("hello")

    assert exc_info.value.kind == LLMErrorKind.TIMEOUT
    assert sdk.models.generate_content.call_count == 2
