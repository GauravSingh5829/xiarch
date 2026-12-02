"""Per-run execution context holding isolated directories and trace paths."""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4


@dataclass(frozen=True)
class RunContext:
    """Immutable paths and identifier for a single agent run."""

    run_id: str
    run_dir: Path
    trace_path: Path
    workspace_dir: Path


def create_run_context(runs_dir: Path, run_id: str | None = None) -> RunContext:
    """Create a RunContext and ensure `runs/<run_id>/workspace/` exists on disk."""
    effective_run_id = run_id or (
        f"{datetime.now(tz=UTC).strftime('%Y%m%d_%H%M%S')}_{uuid4().hex[:8]}"
    )
    run_dir = runs_dir / effective_run_id
    workspace_dir = run_dir / "workspace"
    trace_path = run_dir / "trace.jsonl"

    workspace_dir.mkdir(parents=True, exist_ok=True)
    return RunContext(
        run_id=effective_run_id,
        run_dir=run_dir,
        trace_path=trace_path,
        workspace_dir=workspace_dir,
    )
