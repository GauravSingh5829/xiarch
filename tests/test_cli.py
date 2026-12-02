"""Tests for the CLI entrypoint and RunContext integration."""

import logging
from pathlib import Path

from auditor.cli import main


def test_cli_creates_run_context_and_trace_file(tmp_path: Path, capsys) -> None:
    exit_code = main(
        ["Audit https://github.com/owner/repo", "--verbose", "--inject-failure", "timeout"]
    )

    # Close file handlers created by CLI so tmp_path cleanup works cleanly on Windows
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()

    assert exit_code == 0
    captured = capsys.readouterr()
    assert "goal='Audit https://github.com/owner/repo'" in captured.out
    assert "verbose=True" in captured.out
    assert "inject_failure='timeout'" in captured.out

    run_dirs = list((tmp_path / "runs").iterdir())
    assert len(run_dirs) == 1
    assert (run_dirs[0] / "workspace").is_dir()
    assert (run_dirs[0] / "trace.jsonl").is_file()
