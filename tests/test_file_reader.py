"""Tests for FileReaderTool workspace confinement, slicing, binary detection, and injection."""

from pathlib import Path

import pytest

from auditor.failure_injection import FailureInjector, FailureMode
from auditor.models import ToolErrorType
from auditor.run_context import create_run_context
from auditor.tools.file_reader import FileReaderTool


def test_file_reader_reads_line_slice_and_caps_output(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="fr_ok")
    sample = ctx.workspace_dir / "owner__repo" / "sample.py"
    sample.parent.mkdir(parents=True, exist_ok=True)
    sample.write_text("line1\nline2\nline3\nline4\n", encoding="utf-8")

    tool = FileReaderTool(ctx)
    res = tool.run({"path": "owner__repo/sample.py", "start_line": 2, "end_line": 3})

    assert res.ok is True
    assert res.data["total_lines"] == 4
    assert res.data["content"] == "line2\nline3"
    assert res.data["truncated"] is False

    big_file = ctx.workspace_dir / "big.txt"
    big_file.write_text("x" * 250, encoding="utf-8")
    capped = tool.run({"path": "big.txt", "max_chars": 100})
    assert capped.ok is True
    assert capped.data["truncated"] is True
    assert len(capped.data["content"]) == 100


def test_file_reader_blocks_path_traversal(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="fr_sec")
    outside = tmp_path / "secret.txt"
    outside.write_text("top-secret", encoding="utf-8")

    tool = FileReaderTool(ctx)

    traversal_res = tool.run({"path": "../../secret.txt"})
    assert traversal_res.ok is False
    assert traversal_res.error is not None
    assert traversal_res.error.type == ToolErrorType.INVALID_INPUT

    abs_res = tool.run({"path": str(outside)})
    assert abs_res.ok is False
    assert abs_res.error is not None
    assert abs_res.error.type == ToolErrorType.INVALID_INPUT


def test_file_reader_blocks_escaping_symlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="fr_sym")
    outside = tmp_path / "secret.txt"
    outside.write_text("top-secret", encoding="utf-8")
    symlink_path = ctx.workspace_dir / "escape_link.txt"

    try:
        symlink_path.symlink_to(outside)
    except OSError:
        # On Windows without Developer Mode, simulate symlink resolution escaping workspace
        original_resolve = Path.resolve

        def fake_resolve(self: Path, strict: bool = False) -> Path:
            if self.name == "escape_link.txt":
                return outside
            return original_resolve(self, strict=strict)

        monkeypatch.setattr(Path, "resolve", fake_resolve)

    tool = FileReaderTool(ctx)
    sym_res = tool.run({"path": "escape_link.txt"})
    assert sym_res.ok is False
    assert sym_res.error is not None
    assert sym_res.error.type == ToolErrorType.INVALID_INPUT


def test_file_reader_rejects_binary_and_missing_files(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="fr_bin")
    bin_file = ctx.workspace_dir / "data.bin"
    bin_file.write_bytes(b"\x00\x01\x02\xff")

    tool = FileReaderTool(ctx)
    bin_res = tool.run({"path": "data.bin"})
    assert bin_res.ok is False
    assert bin_res.error is not None
    assert bin_res.error.type == ToolErrorType.INVALID_INPUT

    missing_res = tool.run({"path": "nope.txt"})
    assert missing_res.ok is False
    assert missing_res.error is not None
    assert missing_res.error.type == ToolErrorType.NOT_FOUND


@pytest.mark.parametrize(
    ("mode", "expected_error"),
    [
        (FailureMode.NOT_FOUND, ToolErrorType.NOT_FOUND),
        (FailureMode.TIMEOUT, ToolErrorType.TIMEOUT),
        (FailureMode.TOOL_CRASH, ToolErrorType.UNEXPECTED),
    ],
)
def test_file_reader_failure_injection(
    tmp_path: Path, mode: FailureMode, expected_error: ToolErrorType
) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id=f"fr_{mode.value}")
    target = ctx.workspace_dir / "hello.txt"
    target.write_text("hello", encoding="utf-8")

    tool = FileReaderTool(ctx, failure_injector=FailureInjector(mode, once=True))
    first = tool.run({"path": "hello.txt"})
    assert first.ok is False
    assert first.error is not None
    assert first.error.type == expected_error

    second = tool.run({"path": "hello.txt"})
    assert second.ok is True
    assert second.data["content"] == "hello"


def test_file_reader_rejects_start_line_exceeding_total_lines(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="fr_oob")
    (ctx.workspace_dir / "short.txt").write_text("one\ntwo\n", encoding="utf-8")

    tool = FileReaderTool(ctx)
    res = tool.run({"path": "short.txt", "start_line": 5})

    assert res.ok is False
    assert res.error is not None
    assert res.error.type == ToolErrorType.INVALID_INPUT
    assert "total_lines (2)" in res.error.message
