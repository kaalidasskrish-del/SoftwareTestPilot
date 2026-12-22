from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from .errors import CheckerError
from .models import RunReport, TestOutcome
from .service import persist_report, run_check, run_demo


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qa-platform",
        description="Deterministic, evidence-first QA checker (Brick 0) with platform spine (Brick 1).",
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
    demo.add_argument(
        "--persist",
        action="store_true",
        help="Store the run in the platform database so the API and UI can show it.",
    )
    demo.add_argument(
        "--project",
        default="sample-orders",
        help="Project key used when --persist is set.",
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
    check.add_argument(
        "--persist",
        action="store_true",
        help="Store the run in the platform database so the API and UI can show it.",
    )
    check.add_argument(
        "--project",
        default="sample-orders",
        help="Project key used when --persist is set.",
    )

    serve = subparsers.add_parser(
        "serve",
        help="Run the control plane API and web UI on localhost.",
    )
    serve.add_argument("--host", default="127.0.0.1", help="Bind address (localhost only).")
    serve.add_argument("--port", type=int, default=8000, help="Port to listen on.")

    db = subparsers.add_parser(
        "db",
        help="Database maintenance (Alembic migrations).",
    )
    db_subparsers = db.add_subparsers(dest="db_command", required=True)
    db_subparsers.add_parser(
        "upgrade",
        help="Apply all Alembic migrations to the configured database, then seed defaults.",
    )

    worker = subparsers.add_parser(
        "worker",
        help="Run the Temporal worker that executes durable runs (Brick 2).",
    )
    worker.add_argument(
        "--address",
        default=None,
        help="Temporal frontend address (default: QA_TEMPORAL_ADDRESS or 127.0.0.1:7233).",
    )
    worker.add_argument(
        "--task-queue",
        default=None,
        help="Task queue to poll (default: QA_TEMPORAL_TASK_QUEUE or qa-platform).",
    )

    return parser


def _configure_stdout() -> None:
    """Print report text correctly on Windows consoles.

    Windows Python defaults stdout to the locale encoding (cp1252), which
    cannot represent characters such as the em dash used in test names.
    Force UTF-8 and replace anything the console still cannot render, so a
    terminal never garbles or crashes on report output.
    """
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):  # pragma: no cover - closed/stdout swapped
            pass


def _find_alembic_ini() -> Path | None:
    """Locate alembic.ini from the working directory upward, then the package root.

    Editable installs keep ``alembic.ini`` at the repository root next to
    ``src/``; running from the repository finds it via the working directory.
    Either search is enough, so both are tried.
    """
    starts = (Path.cwd(), Path(__file__).resolve().parent)
    seen: set[Path] = set()
    for start in starts:
        for directory in (start, *start.parents):
            if directory in seen:
                continue
            seen.add(directory)
            candidate = directory / "alembic.ini"
            if candidate.is_file():
                return candidate
    return None


def _db_upgrade() -> int:
    """Apply all Alembic migrations to the configured database, then seed defaults.

    This is the deployment path: schema comes from migrations only (never
    ``create_all``), so a model that drifted from its migration fails loudly
    instead of silently patching the database.
    """
    ini = _find_alembic_ini()
    if ini is None:
        print("ERROR: alembic.ini not found; run from the repository.", file=sys.stderr)
        return 2

    try:
        from alembic import command as alembic_command
        from alembic.config import Config
    except ImportError:  # pragma: no cover - alembic is a hard dependency
        print("ERROR: alembic is not installed.", file=sys.stderr)
        return 2

    from .storage import seed_defaults

    alembic_command.upgrade(Config(str(ini)), "head")
    seed_defaults()
    print("Database migrated to head; default tenant and project ensured.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    _configure_stdout()
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "serve":
        from .control_api import serve

        if args.host not in {"127.0.0.1", "localhost"}:
            print("ERROR: only localhost binds are allowed.", file=sys.stderr)
            return 2
        serve(host=args.host, port=args.port)
        return 0

    if args.command == "db":
        if args.db_command == "upgrade":
            return _db_upgrade()
        parser.error(f"Unknown db command: {args.db_command}")  # pragma: no cover
        return 2  # pragma: no cover

    if args.command == "worker":
        from .worker import serve_worker

        return serve_worker(address=args.address, task_queue=args.task_queue)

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

    if getattr(args, "persist", False):
        try:
            run_id = persist_report(report, project_key=args.project, kind=args.command)
        except CheckerError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        print(f"Stored run: {run_id}")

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
