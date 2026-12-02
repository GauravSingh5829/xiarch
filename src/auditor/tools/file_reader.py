"""Workspace-confined file reader tool."""

from pathlib import Path

from pydantic import BaseModel, Field

from auditor.failure_injection import FailureInjector
from auditor.models import ToolErrorType, ToolResult
from auditor.run_context import RunContext
from auditor.tools.base import Tool


def resolve_workspace_path(workspace_dir: Path, raw_path: str) -> Path:
    """Resolve `raw_path` strictly inside `workspace_dir`, blocking traversal and symlinks."""
    workspace_root = workspace_dir.resolve()
    candidate_input = Path(raw_path)
    if candidate_input.is_absolute():
        resolved = candidate_input.resolve()
    else:
        resolved = (workspace_root / candidate_input).resolve()

    if not resolved.is_relative_to(workspace_root):
        raise ValueError(f"Path '{raw_path}' escapes the workspace directory.")
    return resolved


class FileReaderInput(BaseModel):
    """Validated input schema for the `file_reader` tool."""

    path: str = Field(min_length=1, description="Path relative to the run workspace.")
    start_line: int = Field(default=1, ge=1)
    end_line: int | None = Field(default=None, ge=1)
    max_chars: int = Field(default=20_000, ge=100, le=200_000)


class FileReaderTool(Tool):
    """Reads text files strictly inside `RunContext.workspace_dir`."""

    name = "file_reader"
    description = (
        "Read a text file inside the run workspace with optional start_line/end_line "
        "and output size capping."
    )
    input_schema = FileReaderInput

    def __init__(
        self,
        run_context: RunContext,
        *,
        failure_injector: FailureInjector | None = None,
    ) -> None:
        self._run_context = run_context
        self._failure_injector = failure_injector

    def _run(self, params: FileReaderInput) -> ToolResult | dict[str, object]:
        if params.end_line is not None and params.end_line < params.start_line:
            return ToolResult.failure(
                ToolErrorType.INVALID_INPUT,
                f"end_line ({params.end_line}) must be >= start_line ({params.start_line}).",
            )

        workspace_root = self._run_context.workspace_dir.resolve()
        try:
            target = resolve_workspace_path(workspace_root, params.path)
        except ValueError as exc:
            return ToolResult.failure(ToolErrorType.INVALID_INPUT, str(exc))

        if target == workspace_root:
            return ToolResult.failure(
                ToolErrorType.INVALID_INPUT,
                "Path must point to a file, not the workspace root directory.",
            )

        if self._failure_injector is not None:
            self._failure_injector.intercept_io(params.path)

        if not target.exists():
            return ToolResult.failure(
                ToolErrorType.NOT_FOUND,
                f"File '{params.path}' does not exist in workspace.",
            )
        if not target.is_file():
            return ToolResult.failure(
                ToolErrorType.INVALID_INPUT,
                f"Path '{params.path}' is not a regular file.",
            )

        raw_bytes = target.read_bytes()
        if b"\x00" in raw_bytes:
            return ToolResult.failure(
                ToolErrorType.INVALID_INPUT,
                f"Refusing to read binary file '{params.path}'.",
            )
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            return ToolResult.failure(
                ToolErrorType.INVALID_INPUT,
                f"Refusing to read non-UTF-8/binary file '{params.path}'.",
            )

        lines = text.splitlines()
        total_lines = len(lines)
        if params.start_line > total_lines:
            return ToolResult.failure(
                ToolErrorType.INVALID_INPUT,
                f"start_line ({params.start_line}) exceeds total_lines ({total_lines}).",
            )

        start_idx = params.start_line - 1
        end_idx = params.end_line if params.end_line is not None else total_lines
        selected_lines = lines[start_idx:end_idx]
        content = "\n".join(selected_lines)

        truncated = False
        if len(content) > params.max_chars:
            content = content[: params.max_chars]
            truncated = True

        rel_path = target.relative_to(workspace_root).as_posix()
        return {
            "path": rel_path,
            "total_lines": total_lines,
            "start_line": params.start_line,
            "end_line": min(end_idx, total_lines),
            "truncated": truncated,
            "content": content,
        }
