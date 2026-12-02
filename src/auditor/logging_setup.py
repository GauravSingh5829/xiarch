"""Structured JSON file logging and human-readable console logging."""

import json
import logging
from datetime import UTC, datetime

from auditor.run_context import RunContext

EXTRA_LOG_FIELDS = ("event", "step_id", "tool", "attempt", "duration_ms", "error_type")


def _resolve_log_level(level_name: str) -> int:
    """Resolve a logging level name string to an integer level, defaulting to INFO."""
    level = logging.getLevelNamesMapping().get(level_name.upper())
    if isinstance(level, int):
        return level
    return logging.INFO


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON objects, including structured extra fields."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in EXTRA_LOG_FIELDS:
            if field in record.__dict__:
                payload[field] = record.__dict__[field]
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def setup_logging(
    run_context: RunContext,
    *,
    log_level: str = "INFO",
    verbose: bool = False,
) -> RunContext:
    """Configure console + per-run JSONL trace logging using the provided RunContext."""
    run_context.trace_path.parent.mkdir(parents=True, exist_ok=True)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)

    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)
        handler.close()

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.DEBUG if verbose else _resolve_log_level(log_level))
    console_handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
    )

    file_handler = logging.FileHandler(run_context.trace_path, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(JsonLogFormatter())

    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)

    return run_context
