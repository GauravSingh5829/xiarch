"""Core Pydantic v2 data models for plans, tool execution, and audit reports."""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class ToolErrorType(StrEnum):
    """Typed failure categories returned by tools."""

    TIMEOUT = "timeout"
    INVALID_INPUT = "invalid_input"
    NOT_FOUND = "not_found"
    RATE_LIMITED = "rate_limited"
    UNEXPECTED = "unexpected"


class ToolError(BaseModel):
    """Structured error information for a failed tool call."""

    type: ToolErrorType
    message: str
    details: dict[str, Any] | None = None


class ToolResult(BaseModel):
    """Outcome of a single tool invocation. Tools always return this and never raise."""

    ok: bool
    data: Any = None
    error: ToolError | None = None
    duration_ms: float = Field(ge=0.0)

    @model_validator(mode="after")
    def _validate_ok_and_error_consistency(self) -> "ToolResult":
        if self.ok and self.error is not None:
            raise ValueError("A successful ToolResult (ok=True) must not have an error.")
        if not self.ok and self.error is None:
            raise ValueError("A failed ToolResult (ok=False) must include a ToolError.")
        return self

    @classmethod
    def success(cls, data: Any = None, duration_ms: float = 0.0) -> "ToolResult":
        """Construct a successful ToolResult."""
        return cls(ok=True, data=data, error=None, duration_ms=duration_ms)

    @classmethod
    def failure(
        cls,
        error_type: ToolErrorType,
        message: str,
        duration_ms: float = 0.0,
        details: dict[str, Any] | None = None,
    ) -> "ToolResult":
        """Construct a failed ToolResult."""
        return cls(
            ok=False,
            data=None,
            error=ToolError(type=error_type, message=message, details=details),
            duration_ms=duration_ms,
        )


class Step(BaseModel):
    """A single planned action referencing a registered tool."""

    id: str
    description: str
    tool_name: str
    tool_input: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)


class Plan(BaseModel):
    """Execution plan produced by the planner for a user goal."""

    goal: str
    steps: list[Step] = Field(default_factory=list)
    rationale: str | None = None


class StepResult(BaseModel):
    """Recorded outcome of executing a planned step."""

    step_id: str
    tool_name: str
    result: ToolResult
    attempts: int = Field(default=1, ge=1)


class Report(BaseModel):
    """Final structured audit report produced for a goal."""

    goal: str
    summary: str
    findings: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    step_results: list[StepResult] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
