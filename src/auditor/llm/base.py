"""Abstract base class and typed error definitions for LLM clients."""

from abc import ABC, abstractmethod
from enum import StrEnum
from typing import Any

from pydantic import BaseModel


class LLMErrorKind(StrEnum):
    """Typed failure categories for LLM calls."""

    AUTH = "auth"
    BAD_REQUEST = "bad_request"
    RATE_LIMITED = "rate_limited"
    SERVER = "server"
    TIMEOUT = "timeout"
    EMPTY_RESPONSE = "empty_response"


class LLMError(Exception):
    """Typed exception raised by LLMClient implementations."""

    def __init__(
        self,
        kind: LLMErrorKind,
        message: str,
        *,
        status_code: int | None = None,
        cause: Exception | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.status_code = status_code
        self.cause = cause


class LLMClient(ABC):
    """Contract for language model providers used by the planner and synthesizer."""

    @abstractmethod
    def generate(
        self,
        prompt: str,
        system: str | None = None,
        json_schema: dict[str, Any] | type[BaseModel] | None = None,
    ) -> str:
        """Generate a text (or JSON) response for the given prompt.

        Args:
            prompt: User/task prompt content.
            system: Optional system instruction.
            json_schema: Optional JSON schema dict or Pydantic model class to constrain output.

        Returns:
            Raw string response from the model.
        """
