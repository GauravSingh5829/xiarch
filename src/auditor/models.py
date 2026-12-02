"""Core Pydantic v2 data models for plans, tool execution, and audit reports."""

from enum import StrEnum
from typing import Any, Literal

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
    expected_outcome: str


class Plan(BaseModel):
    """Execution plan produced by the planner for a user goal."""

    goal: str
    steps: list[Step] = Field(default_factory=list)
    rationale: str | None = None

    @model_validator(mode="after")
    def _validate_steps_dag(self) -> "Plan":
        seen_ids: set[str] = set()
        for step in self.steps:
            if step.id in seen_ids:
                raise ValueError(f"Duplicate step id '{step.id}' in plan.")
            seen_ids.add(step.id)

        deps_by_id: dict[str, list[str]] = {}
        for step in self.steps:
            for dep_id in step.depends_on:
                if dep_id not in seen_ids:
                    raise ValueError(
                        f"Step '{step.id}' depends on unknown step id '{dep_id}'."
                    )
            deps_by_id[step.id] = step.depends_on

        # 3-color DFS cycle detection: 0 = unvisited, 1 = visiting, 2 = visited
        state: dict[str, int] = {step_id: 0 for step_id in seen_ids}

        def visit(node: str) -> None:
            state[node] = 1
            for dep in deps_by_id[node]:
                if state[dep] == 1:
                    raise ValueError(f"Dependency cycle detected involving step '{dep}'.")
                if state[dep] == 0:
                    visit(dep)
            state[node] = 2

        for step in self.steps:
            if state[step.id] == 0:
                visit(step.id)

        return self


class StepResult(BaseModel):
    """Recorded outcome of executing a planned step."""

    step_id: str
    tool_name: str
    result: ToolResult
    attempts: int = Field(default=1, ge=1)


class Finding(BaseModel):
    """A structured audit finding discovered in the target repository."""

    file: str
    line: int | None = Field(default=None, ge=1)
    rule: str
    severity: Literal["info", "low", "medium", "high"]
    message: str
    suggested_fix: str | None = None


class Report(BaseModel):
    """Final structured audit report produced for a goal."""

    goal: str
    summary: str
    findings: list[Finding] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    step_results: list[StepResult] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
