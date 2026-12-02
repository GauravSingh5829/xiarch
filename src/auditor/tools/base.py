"""Abstract Tool interface with safe, non-throwing execution."""

import time
from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, ValidationError

from auditor.models import ToolErrorType, ToolResult


class Tool(ABC):
    """Base class for all agent tools.

    Subclasses define `name`, `description`, `input_schema`, and `_run(params)`.
    Callers invoke `run(raw_input)`, which validates input, measures duration,
    and guarantees a `ToolResult` is returned without raising exceptions.
    """

    name: str
    description: str
    input_schema: type[BaseModel]

    def run(self, raw_input: dict[str, Any] | BaseModel | None = None) -> ToolResult:
        """Validate input, execute `_run`, and return a typed ToolResult. Never raises."""
        started = time.perf_counter()
        try:
            payload = {} if raw_input is None else raw_input
            params = (
                payload
                if isinstance(payload, self.input_schema)
                else self.input_schema.model_validate(payload)
            )
        except ValidationError as exc:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return ToolResult.failure(
                error_type=ToolErrorType.INVALID_INPUT,
                message=f"Invalid input for tool '{self.name}': {exc}",
                duration_ms=elapsed_ms,
                details={"validation_errors": exc.errors()},
            )

        try:
            outcome = self._run(params)
        except TimeoutError as exc:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return ToolResult.failure(
                error_type=ToolErrorType.TIMEOUT,
                message=str(exc) or f"Tool '{self.name}' timed out.",
                duration_ms=elapsed_ms,
            )
        except FileNotFoundError as exc:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return ToolResult.failure(
                error_type=ToolErrorType.NOT_FOUND,
                message=str(exc) or f"Resource not found in tool '{self.name}'.",
                duration_ms=elapsed_ms,
            )
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return ToolResult.failure(
                error_type=ToolErrorType.UNEXPECTED,
                message=f"Unexpected error in tool '{self.name}': {exc}",
                duration_ms=elapsed_ms,
                details={"exception_type": type(exc).__name__},
            )

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        if isinstance(outcome, ToolResult):
            if outcome.duration_ms == 0.0:
                return outcome.model_copy(update={"duration_ms": elapsed_ms})
            return outcome
        return ToolResult.success(data=outcome, duration_ms=elapsed_ms)

    @abstractmethod
    def _run(self, params: Any) -> ToolResult | Any:
        """Execute tool logic with validated parameters."""
