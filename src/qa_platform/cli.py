from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from .errors import CheckerError
from .models import RunReport, TestOutcome
from .service import run_check, run_demo


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qa-platform",
        description="Deterministic, evidence-first QA checker (Brick 0).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    demo = subparsers.add_parser(
        "demo",
        help="Start the local sample API, run checks, and write a report.",
    )
    demo.add_argument(
        "--fixed",
        action="store_true",
        help="Run against the bug-free control version of the sample API.",
    )
    demo.add_argument(
        "--output",
        type=Path,
        default=Path("reports/latest"),
        help="Directory for report.md and report.json.",
    )

    check = subparsers.add_parser(
        "check",
        help="Check an already-running local API (localhost only).",
    )
    check.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Local base URL, e.g. http://127.0.0.1:8000",
    )
    check.add_argument(
        "--output",
        type=Path,
        default=Path("reports/latest"),
        help="Directory for report.md and report.json.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        if args.command == "demo":
            report = run_demo(fixed=args.fixed, output_dir=args.output)
            mode = "bug-free control" if args.fixed else "buggy sample"
        elif args.command == "check":
            report = run_check(args.base_url, output_dir=args.output)
            mode = "target check"
        else:  # pragma: no cover - argparse enforces commands
            parser.error(f"Unknown command: {args.command}")
            return 2
    except CheckerError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    _print_report(report, args.output, mode)
    return 1 if report.summary.failed else 0


def _print_report(report: RunReport, output_dir: Path, mode: str) -> None:
    summary = report.summary
    print(f"{report.title} ({mode})")
    print(f"Target: {report.base_url}")
    print(
        f"Results: {summary.passed} passed, {summary.failed} failed, "
        f"{summary.not_run} not run (total {summary.total})"
    )

    for result in report.results:
        if result.outcome == TestOutcome.FAILED:
            print(f"  FAILED: {result.name}")
            if result.reason:
                print(f"          {result.reason}")
        elif result.outcome == TestOutcome.NOT_RUN:
            print(f"  NOT RUN: {result.name}")
            if result.reason:
                print(f"            {result.reason}")

    print(f"Report: {output_dir / 'report.md'}")
    print(f"JSON:   {output_dir / 'report.json'}")


if __name__ == "__main__":
    raise SystemExit(main())
