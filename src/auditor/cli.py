"""Command-line entrypoint for repo-auditor-agent."""

import argparse
import logging
from collections.abc import Sequence

from auditor.config import get_settings
from auditor.logging_setup import setup_logging
from auditor.run_context import create_run_context


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="auditor",
        description="Audit a GitHub repository and produce a structured report.",
    )
    parser.add_argument("goal", help="Natural-language audit goal.")
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug-level console output.",
    )
    parser.add_argument(
        "--inject-failure",
        dest="inject_failure",
        default=None,
        metavar="NAME",
        help="Optional failure mode name to inject for resilience testing.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments, initialize RunContext and logging, and print parsed arguments."""
    parser = build_parser()
    args = parser.parse_args(argv)

    settings = get_settings()
    run_context = create_run_context(settings.runs_dir)
    setup_logging(run_context, log_level=settings.log_level, verbose=args.verbose)

    logger = logging.getLogger(__name__)
    logger.info(
        "Initialized auditor CLI (run_id=%s, trace=%s)",
        run_context.run_id,
        run_context.trace_path,
        extra={"event": "cli_initialized"},
    )

    print(
        f"goal={args.goal!r} verbose={args.verbose} "
        f"inject_failure={args.inject_failure!r} run_id={run_context.run_id!r}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
