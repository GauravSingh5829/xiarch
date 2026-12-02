"""Static analyzer tool combining ruff JSON diagnostics and pure-Python AST metrics."""

import ast
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from auditor.failure_injection import FailureInjector
from auditor.models import Finding, ToolErrorType, ToolResult
from auditor.run_context import RunContext
from auditor.tools.base import Tool
from auditor.tools.file_reader import resolve_workspace_path

_TODO_FIXME_RE = re.compile(r"\b(TODO|FIXME)\b", re.IGNORECASE)
_SEVERITY_RANK: dict[str, int] = {"high": 0, "medium": 1, "low": 2, "info": 3}


def _map_ruff_severity(code: str) -> Literal["info", "low", "medium", "high"]:
    """Map ruff rule prefixes to Finding severity levels."""
    upper = code.upper()
    if upper.startswith(("S", "B", "F")):
        return "high" if upper.startswith("S") else "medium"
    if upper.startswith(("E", "W", "N", "UP")):
        return "low"
    return "info"


def _compute_python_metrics(file_path: Path, rel_path: str) -> dict[str, Any]:
    """Compute pure-Python static metrics via AST and line scanning without executing code."""
    source = file_path.read_text(encoding="utf-8", errors="replace")
    lines = source.splitlines()
    file_length = len(lines)
    todo_fixme_count = sum(len(_TODO_FIXME_RE.findall(line)) for line in lines)

    longest_function: dict[str, Any] | None = None
    missing_docstrings: list[dict[str, Any]] = []
    syntax_error: str | None = None

    try:
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError as exc:
        syntax_error = f"{exc.msg} (line {exc.lineno})"
        tree = None

    if tree is not None:
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                end_lineno = getattr(node, "end_lineno", None) or node.lineno
                func_lines = max(1, end_lineno - node.lineno + 1)
                if longest_function is None or func_lines > longest_function["lines"]:
                    longest_function = {
                        "name": node.name,
                        "line": node.lineno,
                        "lines": func_lines,
                    }
                if ast.get_docstring(node) is None:
                    missing_docstrings.append(
                        {"kind": "function", "name": node.name, "line": node.lineno}
                    )
            elif isinstance(node, ast.ClassDef) and ast.get_docstring(node) is None:
                missing_docstrings.append(
                    {"kind": "class", "name": node.name, "line": node.lineno}
                )

    return {
        "file": rel_path,
        "file_length": file_length,
        "longest_function": longest_function,
        "todo_fixme_count": todo_fixme_count,
        "missing_docstring_count": len(missing_docstrings),
        "missing_docstring_examples": missing_docstrings[:5],
        "syntax_error": syntax_error,
    }


class StaticAnalyzerInput(BaseModel):
    """Validated input schema for the `static_analyzer` tool."""

    target_path: str = Field(
        default=".",
        description="File or directory path inside the run workspace to analyze.",
    )
    timeout_seconds: float = Field(default=15.0, gt=0.0, le=120.0)
    max_findings: int = Field(default=100, ge=1, le=500)
    max_metrics: int = Field(default=50, ge=1, le=500)


class StaticAnalyzerTool(Tool):
    """Runs ruff (JSON) and pure-Python AST metrics on downloaded Python files."""

    name = "static_analyzer"
    description = (
        "Statically analyze downloaded Python files in the workspace using ruff and "
        "pure-Python AST metrics without executing any repository code."
    )
    input_schema = StaticAnalyzerInput

    def __init__(
        self,
        run_context: RunContext,
        *,
        ruff_executable: str | None = None,
        failure_injector: FailureInjector | None = None,
    ) -> None:
        self._run_context = run_context
        self._ruff_executable = ruff_executable or self._default_ruff_executable()
        self._failure_injector = failure_injector

    @staticmethod
    def _default_ruff_executable() -> str:
        sibling = Path(sys.executable).with_name("ruff.exe" if sys.platform == "win32" else "ruff")
        if sibling.is_file():
            return str(sibling)
        return "ruff"

    def _run_ruff(
        self, files: list[Path], workspace_root: Path, timeout_seconds: float
    ) -> tuple[bool, str | None, list[Finding]] | ToolResult:
        cmd = [
            self._ruff_executable,
            "check",
            "--isolated",
            "--output-format",
            "json",
            "--no-cache",
            *[str(f) for f in files],
        ]
        try:
            if self._failure_injector is not None:
                injected = self._failure_injector.intercept_subprocess(cmd)
                proc = injected or subprocess.run(
                    cmd,
                    cwd=workspace_root,
                    capture_output=True,
                    text=True,
                    timeout=timeout_seconds,
                    check=False,
                )
            else:
                proc = subprocess.run(
                    cmd,
                    cwd=workspace_root,
                    capture_output=True,
                    text=True,
                    timeout=timeout_seconds,
                    check=False,
                )
        except subprocess.TimeoutExpired:
            return ToolResult.failure(
                ToolErrorType.TIMEOUT,
                f"ruff timed out after {timeout_seconds}s.",
            )
        except FileNotFoundError:
            return (
                False,
                "ruff executable not found; degraded to pure-Python AST metrics only.",
                [],
            )

        stdout = (proc.stdout or "").strip()
        if not stdout:
            if proc.returncode not in (0, 1):
                return ToolResult.failure(
                    ToolErrorType.UNEXPECTED,
                    f"ruff exited with code {proc.returncode}: {proc.stderr.strip()}",
                )
            return (True, None, [])

        try:
            diagnostics = json.loads(stdout)
        except json.JSONDecodeError as exc:
            return ToolResult.failure(
                ToolErrorType.UNEXPECTED,
                f"Malformed JSON output from ruff: {exc}",
                details={"stderr": proc.stderr.strip()},
            )

        if not isinstance(diagnostics, list):
            return ToolResult.failure(
                ToolErrorType.UNEXPECTED,
                "Expected a JSON list from ruff.",
            )

        findings: list[Finding] = []
        for item in diagnostics:
            if not isinstance(item, dict):
                continue
            filename = str(item.get("filename", ""))
            try:
                rel_file = Path(filename).resolve().relative_to(workspace_root).as_posix()
            except ValueError:
                rel_file = filename
            location = item.get("location") or {}
            line = location.get("row") if isinstance(location, dict) else None
            code = str(item.get("code") or "RUFF")
            fix = item.get("fix")
            suggested_fix = fix.get("message") if isinstance(fix, dict) else None

            findings.append(
                Finding(
                    file=rel_file,
                    line=line if isinstance(line, int) and line >= 1 else None,
                    rule=code,
                    severity=_map_ruff_severity(code),
                    message=str(item.get("message") or "Ruff diagnostic"),
                    suggested_fix=suggested_fix,
                )
            )

        return (True, None, findings)

    def _run(self, params: StaticAnalyzerInput) -> ToolResult | dict[str, Any]:
        workspace_root = self._run_context.workspace_dir.resolve()
        try:
            target = resolve_workspace_path(workspace_root, params.target_path)
        except ValueError as exc:
            return ToolResult.failure(ToolErrorType.INVALID_INPUT, str(exc))

        if not target.exists():
            return ToolResult.failure(
                ToolErrorType.NOT_FOUND,
                f"Target path '{params.target_path}' does not exist in workspace.",
            )

        if target.is_file():
            py_files = [target] if target.suffix == ".py" else []
        else:
            py_files = sorted(p for p in target.rglob("*.py") if p.is_file())

        if not py_files:
            return {
                "analyzed_files": 0,
                "ruff_available": True,
                "ruff_notice": None,
                "total_findings": 0,
                "findings_truncated": False,
                "counts_by_severity": {},
                "counts_by_rule": {},
                "findings": [],
                "metrics_truncated": False,
                "metrics": [],
            }

        ruff_outcome = self._run_ruff(py_files, workspace_root, params.timeout_seconds)
        if isinstance(ruff_outcome, ToolResult):
            return ruff_outcome

        ruff_available, ruff_notice, findings = ruff_outcome

        metrics: list[dict[str, Any]] = []
        for py_file in py_files:
            rel_path = py_file.relative_to(workspace_root).as_posix()
            file_metrics = _compute_python_metrics(py_file, rel_path)
            metrics.append(file_metrics)
            if file_metrics["syntax_error"] is not None:
                findings.append(
                    Finding(
                        file=rel_path,
                        line=None,
                        rule="AST-SYNTAX",
                        severity="high",
                        message=f"Python syntax error: {file_metrics['syntax_error']}",
                        suggested_fix="Fix syntax error before running further checks.",
                    )
                )

        sorted_findings = sorted(
            findings,
            key=lambda f: (_SEVERITY_RANK.get(f.severity, 99), f.file, f.line or 0),
        )
        severity_counts = Counter(f.severity for f in sorted_findings)
        rule_counts = Counter(f.rule for f in sorted_findings)
        top_rules = dict(
            sorted(rule_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:15]
        )

        capped_findings = sorted_findings[: params.max_findings]
        findings_truncated = len(sorted_findings) > params.max_findings

        sorted_metrics = sorted(
            metrics,
            key=lambda m: (
                -(m["longest_function"]["lines"] if m["longest_function"] else 0),
                -m["file_length"],
                m["file"],
            ),
        )
        capped_metrics = sorted_metrics[: params.max_metrics]
        metrics_truncated = len(sorted_metrics) > params.max_metrics

        return {
            "analyzed_files": len(py_files),
            "ruff_available": ruff_available,
            "ruff_notice": ruff_notice,
            "total_findings": len(sorted_findings),
            "findings_truncated": findings_truncated,
            "counts_by_severity": dict(severity_counts),
            "counts_by_rule": top_rules,
            "findings": [f.model_dump() for f in capped_findings],
            "metrics_truncated": metrics_truncated,
            "metrics": capped_metrics,
        }
