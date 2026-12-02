"""Tests for ToolRegistry and Tool non-throwing execution."""

import pytest
from pydantic import BaseModel, Field

from auditor.models import ToolErrorType
from auditor.tools.base import Tool
from auditor.tools.registry import ToolRegistry


class EchoInput(BaseModel):
    text: str = Field(min_length=1, description="Text to echo back.")


class EchoTool(Tool):
    name = "echo"
    description = "Echoes the provided text."
    input_schema = EchoInput

    def _run(self, params: EchoInput) -> dict[str, str]:
        return {"echoed": params.text}


class FailingTool(Tool):
    name = "boom"
    description = "Always raises an unexpected RuntimeError."
    input_schema = EchoInput

    def _run(self, params: EchoInput) -> dict[str, str]:
        raise RuntimeError(f"boom on {params.text}")


def test_registry_register_lookup_and_describe() -> None:
    registry = ToolRegistry()
    echo = EchoTool()
    registry.register(echo)

    assert registry.has("echo") is True
    assert registry.has("missing") is False
    assert registry.get("echo") is echo
    assert registry.list_tools() == [echo]

    prompt_desc = registry.describe_for_planner()
    assert "### echo" in prompt_desc
    assert "Echoes the provided text." in prompt_desc
    assert '"text"' in prompt_desc


def test_registry_duplicate_and_missing_errors() -> None:
    registry = ToolRegistry()
    registry.register(EchoTool())

    with pytest.raises(ValueError, match="already registered"):
        registry.register(EchoTool())

    with pytest.raises(KeyError, match="not registered"):
        registry.get("nonexistent")


def test_tool_run_validates_input_and_never_raises() -> None:
    echo = EchoTool()
    ok_res = echo.run({"text": "hello"})
    assert ok_res.ok is True
    assert ok_res.data == {"echoed": "hello"}
    assert ok_res.duration_ms >= 0.0

    bad_res = echo.run({"text": ""})
    assert bad_res.ok is False
    assert bad_res.error is not None
    assert bad_res.error.type == ToolErrorType.INVALID_INPUT

    boom = FailingTool()
    err_res = boom.run({"text": "hi"})
    assert err_res.ok is False
    assert err_res.error is not None
    assert err_res.error.type == ToolErrorType.UNEXPECTED
    assert "boom on hi" in err_res.error.message
