"""Tests for ToolResult and related Pydantic models."""

import pytest
from pydantic import ValidationError

from auditor.models import ToolError, ToolErrorType, ToolResult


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
