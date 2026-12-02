"""Gemini LLM client backed by the official google-genai SDK."""

import logging
from typing import Any

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel
from tenacity import (
    Retrying,
    before_sleep_log,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from auditor.llm.base import LLMClient, LLMError, LLMErrorKind

logger = logging.getLogger(__name__)


def _is_retryable_exception(exc: BaseException) -> bool:
    """Retry only on HTTP 429, 5xx, timeouts, and transport/connection errors."""
    if isinstance(
        exc, (TimeoutError, ConnectionError, httpx.TimeoutException, httpx.TransportError)
    ):
        return True
    if isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", None)
        return code == 429 or (isinstance(code, int) and 500 <= code < 600)
    return False


def _classify_api_error(exc: genai_errors.APIError) -> LLMError:
    """Map a google-genai APIError to a typed LLMError."""
    code = getattr(exc, "code", None)
    message = str(exc) or f"Gemini API error (code={code})"

    if code in (401, 403):
        kind = LLMErrorKind.AUTH
    elif code == 429:
        kind = LLMErrorKind.RATE_LIMITED
    elif isinstance(code, int) and 500 <= code < 600:
        kind = LLMErrorKind.SERVER
    elif isinstance(code, int) and 400 <= code < 500:
        kind = LLMErrorKind.BAD_REQUEST
    else:
        kind = LLMErrorKind.SERVER

    return LLMError(kind, message, status_code=code if isinstance(code, int) else None, cause=exc)


class GeminiLLMClient(LLMClient):
    """LLMClient implementation using Google's Gemini API via google-genai."""

    def __init__(
        self,
        api_key: str,
        model_name: str = "gemini-2.5-flash",
        timeout_seconds: float = 30.0,
        max_retries: int = 3,
        *,
        client: Any | None = None,
    ) -> None:
        if client is None and not api_key:
            raise ValueError("GEMINI_API_KEY must be a non-empty string.")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive.")
        if max_retries < 1:
            raise ValueError("max_retries must be at least 1.")

        self._model_name = model_name
        self._max_retries = max_retries
        if client is not None:
            self._client = client
        else:
            timeout_ms = max(1, int(timeout_seconds * 1000))
            self._client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(timeout=timeout_ms),
            )

    def generate(
        self,
        prompt: str,
        system: str | None = None,
        json_schema: dict[str, Any] | type[BaseModel] | None = None,
    ) -> str:
        """Generate content from Gemini with selective retry and typed error mapping."""
        config_kwargs: dict[str, Any] = {}
        if system is not None:
            config_kwargs["system_instruction"] = system
        if json_schema is not None:
            config_kwargs["response_mime_type"] = "application/json"
            config_kwargs["response_schema"] = json_schema

        config = types.GenerateContentConfig(**config_kwargs) if config_kwargs else None

        retrying = Retrying(
            stop=stop_after_attempt(self._max_retries),
            wait=wait_exponential(multiplier=1, min=1, max=10),
            retry=retry_if_exception(_is_retryable_exception),
            before_sleep=before_sleep_log(logger, logging.WARNING),
            reraise=True,
        )

        try:
            for attempt in retrying:
                with attempt:
                    response = self._client.models.generate_content(
                        model=self._model_name,
                        contents=prompt,
                        config=config,
                    )
                    text = getattr(response, "text", None)
                    if not text or not text.strip():
                        raise LLMError(
                            LLMErrorKind.EMPTY_RESPONSE,
                            "Gemini returned an empty response.",
                        )
                    return text
        except LLMError:
            raise
        except genai_errors.APIError as exc:
            raise _classify_api_error(exc) from exc
        except (
            TimeoutError,
            ConnectionError,
            httpx.TimeoutException,
            httpx.TransportError,
        ) as exc:
            raise LLMError(
                LLMErrorKind.TIMEOUT,
                str(exc) or "Gemini request timed out or lost connection.",
                cause=exc,
            ) from exc

        raise RuntimeError("Unreachable: tenacity retry loop exited without returning or raising.")
