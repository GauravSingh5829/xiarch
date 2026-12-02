"""Tests for structured JSON logging and console log level configuration."""

import json
import logging
from pathlib import Path

from auditor.logging_setup import setup_logging
from auditor.run_context import create_run_context


def _close_root_handlers() -> None:
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()


def test_json_log_formatter_includes_extra_fields_and_honors_log_level(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="log_test")
    returned = setup_logging(ctx, log_level="WARNING", verbose=False)
    assert returned is ctx

    root = logging.getLogger()
    stream_handlers = [
        h for h in root.handlers if type(h) is logging.StreamHandler
    ]
    assert len(stream_handlers) == 1
    assert stream_handlers[0].level == logging.WARNING

    logger = logging.getLogger("auditor.test")
    logger.info(
        "executed step",
        extra={
            "event": "step_completed",
            "step_id": "s1",
            "tool": "git_clone",
            "attempt": 1,
            "duration_ms": 12.3,
            "error_type": None,
        },
    )
    _close_root_handlers()

    lines = ctx.trace_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["message"] == "executed step"
    assert record["event"] == "step_completed"
    assert record["step_id"] == "s1"
    assert record["tool"] == "git_clone"
    assert record["attempt"] == 1
    assert record["duration_ms"] == 12.3
    assert record["error_type"] is None


def test_verbose_overrides_console_log_level_to_debug(tmp_path: Path) -> None:
    ctx = create_run_context(tmp_path / "runs", run_id="verbose_test")
    setup_logging(ctx, log_level="ERROR", verbose=True)

    root = logging.getLogger()
    stream_handlers = [
        h for h in root.handlers if type(h) is logging.StreamHandler
    ]
    assert len(stream_handlers) == 1
    assert stream_handlers[0].level == logging.DEBUG
    _close_root_handlers()
