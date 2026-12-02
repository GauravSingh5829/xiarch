"""Structured JSON file logging and human-readable console logging."""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def setup_logging(
    runs_dir: Path,
    *,
    verbose: bool = False,
    run_id: str | None = None,
) -> Path:
    """Configure console + per-run JSONL trace logging and return the trace file path."""
    runs_dir.mkdir(parents=True, exist_ok=True)
    effective_run_id = run_id or uuid4().hex[:8]
    timestamp = datetime.now(tz=UTC).strftime("%Y%m%d_%H%M%S")
    trace_path = runs_dir / f"run_{timestamp}_{effective_run_id}.jsonl"

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)

    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)
        handler.close()

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    console_handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
    )

    file_handler = logging.FileHandler(trace_path, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(JsonLogFormatter())

    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)

    return trace_path
