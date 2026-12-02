"""Tests for RunContext creation and immutability."""

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from auditor.run_context import RunContext, create_run_context


def test_create_run_context_creates_directories(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    ctx = create_run_context(runs_dir, run_id="test_run_01")

    assert isinstance(ctx, RunContext)
    assert ctx.run_id == "test_run_01"
    assert ctx.run_dir == runs_dir / "test_run_01"
    assert ctx.workspace_dir == runs_dir / "test_run_01" / "workspace"
    assert ctx.trace_path == runs_dir / "test_run_01" / "trace.jsonl"
    assert ctx.workspace_dir.is_dir()

    with pytest.raises(FrozenInstanceError):
        ctx.run_id = "mutated"  # type: ignore[misc]
