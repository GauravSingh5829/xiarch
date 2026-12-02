"""Tests for StaticAnalyzerTool (ruff JSON + pure-Python AST metrics + fallbacks)."""

from pathlib import Path

import pytest

from auditor.failure_injection import FailureInjector, FailureMode
from auditor.models import Finding, ToolErrorType
from auditor.run_context import create_run_context
from auditor.tools.static_analyzer import StaticAnalyzerTool


def test_static_analyzer_runs_ruff_and_ast_metrics(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="sa_ok")
    py_file = ctx.workspace_dir / "owner__repo" / "mod.py"
    py_file.parent.mkdir(parents=True, exist_ok=True)
    py_file.write_text(
        "import os\n\n"
        "# TODO: refactor this\n"
        "def bad_func():\n"
        "    x = 1\n"
        "    return x\n",
        encoding="utf-8",
    )

    tool = StaticAnalyzerTool(ctx)
    res = tool.run({"target_path": "owner__repo"})

    assert res.ok is True
    assert res.data["analyzed_files"] == 1
    assert res.data["ruff_available"] is True

    findings = [Finding.model_validate(item) for item in res.data["findings"]]
    assert any(f.rule == "F401" for f in findings)

    metrics = res.data["metrics"][0]
    assert metrics["file"] == "owner__repo/mod.py"
    assert metrics["file_length"] == 6
    assert metrics["todo_fixme_count"] == 1
    assert metrics["longest_function"]["name"] == "bad_func"
    assert metrics["longest_function"]["lines"] == 3
    assert metrics["missing_docstring_count"] == 1


def test_static_analyzer_degrades_gracefully_when_ruff_missing(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="sa_noruff")
    py_file = ctx.workspace_dir / "script.py"
    py_file.write_text(
        "# FIXME: handle edge case\n"
        "def documented():\n"
        '    """Docstring."""\n'
        "    return 42\n",
        encoding="utf-8",
    )

    tool = StaticAnalyzerTool(ctx, ruff_executable="nonexistent-ruff-binary-xyz")
    res = tool.run({"target_path": "."})

    assert res.ok is True
    assert res.data["ruff_available"] is False
    assert "not found" in res.data["ruff_notice"].lower()
    assert res.data["metrics"][0]["todo_fixme_count"] == 1
    assert res.data["metrics"][0]["missing_docstring_count"] == 0


def test_static_analyzer_blocks_path_traversal(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="sa_sec")
    tool = StaticAnalyzerTool(ctx)
    res = tool.run({"target_path": "../../outside"})

    assert res.ok is False
    assert res.error is not None
    assert res.error.type == ToolErrorType.INVALID_INPUT


@pytest.mark.parametrize(
    ("mode", "expected_error"),
    [
        (FailureMode.TIMEOUT, ToolErrorType.TIMEOUT),
        (FailureMode.BAD_JSON, ToolErrorType.UNEXPECTED),
        (FailureMode.TOOL_CRASH, ToolErrorType.UNEXPECTED),
    ],
)
def test_static_analyzer_failure_injection(
    tmp_path: Path, mode: FailureMode, expected_error: ToolErrorType
) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id=f"sa_{mode.value}")
    py_file = ctx.workspace_dir / "clean.py"
    py_file.write_text('"""Module."""\n\ndef ok() -> int:\n    """Ok."""\n    return 1\n')

    tool = StaticAnalyzerTool(ctx, failure_injector=FailureInjector(mode, once=True))
    first = tool.run({"target_path": "."})
    assert first.ok is False
    assert first.error is not None
    assert first.error.type == expected_error

    second = tool.run({"target_path": "."})
    assert second.ok is True
    assert second.data["analyzed_files"] == 1


def test_static_analyzer_sorts_caps_and_summarizes_findings_and_metrics(
    tmp_path: Path,
) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="sa_caps")

    # File with syntax error (high severity) and short functions
    (ctx.workspace_dir / "z_broken.py").write_text("def oops(:\n    pass\n", encoding="utf-8")

    # File with unused imports (medium), many missing docstrings (>5), and long function
    funcs = "\n".join(f"def fn_{i}():\n    return {i}\n" for i in range(7))
    long_body = "\n".join("    x = 1" for _ in range(10))
    (ctx.workspace_dir / "a_long.py").write_text(
        f"import os\nimport sys\n{funcs}\ndef longest():\n{long_body}\n    return 0\n",
        encoding="utf-8",
    )

    tool = StaticAnalyzerTool(ctx)
    res = tool.run({"target_path": ".", "max_findings": 2, "max_metrics": 1})

    assert res.ok is True
    assert res.data["total_findings"] >= 3
    assert res.data["findings_truncated"] is True
    assert len(res.data["findings"]) == 2
    # High severity (AST-SYNTAX) must come before medium (F401)
    assert res.data["findings"][0]["severity"] == "high"
    assert res.data["counts_by_severity"]["high"] >= 1
    assert len(res.data["counts_by_rule"]) <= 15

    assert res.data["metrics_truncated"] is True
    assert len(res.data["metrics"]) == 1
    top_metric = res.data["metrics"][0]
    assert top_metric["file"] == "a_long.py"
    assert top_metric["longest_function"]["name"] == "longest"
    assert top_metric["missing_docstring_count"] == 8
    assert len(top_metric["missing_docstring_examples"]) == 5


def test_static_analyzer_ignores_workspace_ruff_toml(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="sa_isolated")
    (ctx.workspace_dir / "ruff.toml").write_text('[lint]\nignore = ["F401"]\n', encoding="utf-8")
    (ctx.workspace_dir / "mod.py").write_text("import os\n", encoding="utf-8")

    tool = StaticAnalyzerTool(ctx)
    res = tool.run({"target_path": "."})

    assert res.ok is True
    assert any(f["rule"] == "F401" for f in res.data["findings"])
