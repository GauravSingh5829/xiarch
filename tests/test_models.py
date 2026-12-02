"""Tests for ToolResult, Plan, Step, Finding, and Report Pydantic models."""

import pytest
from pydantic import ValidationError

from auditor.models import Finding, Plan, Report, Step, ToolError, ToolErrorType, ToolResult


def test_tool_result_success_factory() -> None:
    result = ToolResult.success(data={"files": 3}, duration_ms=12.5)

    assert result.ok is True
    assert result.data == {"files": 3}
    assert result.error is None
    assert result.duration_ms == 12.5


@pytest.mark.parametrize(
    "error_type",
    [
        ToolErrorType.TIMEOUT,
        ToolErrorType.INVALID_INPUT,
        ToolErrorType.NOT_FOUND,
        ToolErrorType.RATE_LIMITED,
        ToolErrorType.UNEXPECTED,
    ],
)
def test_tool_result_failure_factory_all_error_types(error_type: ToolErrorType) -> None:
    result = ToolResult.failure(
        error_type=error_type,
        message="something failed",
        duration_ms=4.2,
        details={"code": 500},
    )

    assert result.ok is False
    assert result.data is None
    assert result.error is not None
    assert result.error.type == error_type
    assert result.error.message == "something failed"
    assert result.error.details == {"code": 500}
    assert result.duration_ms == 4.2


def test_tool_result_rejects_inconsistent_state() -> None:
    with pytest.raises(ValidationError):
        ToolResult(
            ok=True,
            error=ToolError(type=ToolErrorType.UNEXPECTED, message="should not exist"),
            duration_ms=1.0,
        )

    with pytest.raises(ValidationError):
        ToolResult(ok=False, error=None, duration_ms=1.0)


def test_tool_result_rejects_negative_duration() -> None:
    with pytest.raises(ValidationError):
        ToolResult(ok=True, data=None, error=None, duration_ms=-0.1)


def test_plan_accepts_valid_dag() -> None:
    plan = Plan(
        goal="Audit repo",
        steps=[
            Step(
                id="clone",
                description="Clone repository",
                tool_name="git_clone",
                expected_outcome="Repository checked out",
            ),
            Step(
                id="scan",
                description="Run static checks",
                tool_name="ruff_check",
                depends_on=["clone"],
                expected_outcome="Lint findings collected",
            ),
        ],
    )
    assert len(plan.steps) == 2
    assert plan.steps[1].expected_outcome == "Lint findings collected"


def test_plan_rejects_duplicate_step_ids() -> None:
    with pytest.raises(ValidationError, match="Duplicate step id"):
        Plan(
            goal="Audit repo",
            steps=[
                Step(
                    id="s1",
                    description="First",
                    tool_name="t1",
                    expected_outcome="ok",
                ),
                Step(
                    id="s1",
                    description="Duplicate",
                    tool_name="t2",
                    expected_outcome="ok",
                ),
            ],
        )


def test_plan_rejects_unknown_depends_on() -> None:
    with pytest.raises(ValidationError, match="unknown step id"):
        Plan(
            goal="Audit repo",
            steps=[
                Step(
                    id="s1",
                    description="First",
                    tool_name="t1",
                    depends_on=["missing"],
                    expected_outcome="ok",
                ),
            ],
        )


def test_plan_rejects_dependency_cycles() -> None:
    with pytest.raises(ValidationError, match="cycle"):
        Plan(
            goal="Audit repo",
            steps=[
                Step(
                    id="a",
                    description="Step A",
                    tool_name="t1",
                    depends_on=["b"],
                    expected_outcome="ok",
                ),
                Step(
                    id="b",
                    description="Step B",
                    tool_name="t2",
                    depends_on=["a"],
                    expected_outcome="ok",
                ),
            ],
        )


def test_finding_and_report_models() -> None:
    finding = Finding(
        file="src/app.py",
        line=42,
        rule="S105",
        severity="high",
        message="Hardcoded secret",
        suggested_fix="Move secret to environment variable.",
    )
    report = Report(
        goal="Audit repo",
        summary="Found 1 high-severity issue.",
        findings=[finding],
    )
    assert report.findings[0].severity == "high"
    assert report.findings[0].line == 42

    with pytest.raises(ValidationError):
        Finding(
            file="src/app.py",
            rule="S105",
            severity="critical",  # type: ignore[arg-type]
            message="Invalid severity",
        )
