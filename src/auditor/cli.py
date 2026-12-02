"""Command-line entrypoint for repo-auditor-agent."""

import argparse
import logging
from collections.abc import Sequence

from auditor.config import get_settings
from auditor.logging_setup import setup_logging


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
    """Parse CLI arguments, initialize logging, and print parsed arguments."""
    parser = build_parser()
    args = parser.parse_args(argv)

    settings = get_settings()
    trace_path = setup_logging(settings.runs_dir, verbose=args.verbose)
    logger = logging.getLogger(__name__)
    logger.info("Initialized auditor CLI (trace=%s)", trace_path)

    print(
        f"goal={args.goal!r} verbose={args.verbose} inject_failure={args.inject_failure!r}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
