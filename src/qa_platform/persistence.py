"""Persist a completed run so it survives restarts and can be served to the UI."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import __version__
from .db_models import Project, Run, RunResult, TestCaseRow, utcnow
from .evidence_store import EvidenceStore
from .models import RunReport, TestOutcome, TestResult


def report_json_text(report: RunReport) -> str:
    """The exact bytes written to `report.json` by the CLI."""
    return json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"


def persist_run(
    session: Session,
    project: Project,
    report: RunReport,
    *,
    kind: str = "check",
    environment_id: int | None = None,
    store: EvidenceStore | None = None,
    run_id: str | None = None,
    finished_at: datetime | None = None,
) -> Run:
    """Store a run, its results, and its evidence files.

    The canonical report document is stored verbatim, so the CLI file, the API
    response, and the UI view are the same bytes.
    """
    evidence_store = store or EvidenceStore()
    identifier = run_id or str(uuid.uuid4())

    run = Run(
        id=identifier,
        project_id=project.id,
        environment_id=environment_id,
        kind=kind,
        base_url=report.base_url,
        status="completed",
        spec_title=report.spec_title,
        spec_version=report.spec_version,
        spec_sha256=report.spec_sha256,
        plan_hash=report.plan_hash,
        tool_version=__version__,
        started_at=report.generated_at,
        finished_at=finished_at or utcnow(),
        summary_total=report.summary.total,
        summary_passed=report.summary.passed,
        summary_failed=report.summary.failed,
        summary_not_run=report.summary.not_run,
        report_json=report_json_text(report),
    )
    session.add(run)

    for position, result in enumerate(report.results, start=1):
        _upsert_test_case(session, project, report, result)
        evidence_path = _store_evidence(evidence_store, identifier, result)
        session.add(
            RunResult(
                run_id=identifier,
                position=position,
                test_key=result.test_id,
                name=result.name,
                operation=result.operation,
                check=result.check,
                risk=result.risk.value,
                outcome=result.outcome.value,
                expected=result.expected,
                actual=result.actual,
                reason=result.reason,
                evidence_path=evidence_path,
            )
        )

    session.flush()
    return run


def _upsert_test_case(
    session: Session,
    project: Project,
    report: RunReport,
    result: TestResult,
) -> TestCaseRow:
    existing = session.scalar(
        select(TestCaseRow).where(
            TestCaseRow.project_id == project.id,
            TestCaseRow.test_key == result.test_id,
        )
    )
    if existing is not None:
        return existing
    row = TestCaseRow(
        project_id=project.id,
        test_key=result.test_id,
        name=result.name,
        operation=result.operation,
        check=result.check,
        risk=result.risk.value,
        spec_sha256=report.spec_sha256,
    )
    session.add(row)
    session.flush()
    return row


def _store_evidence(store: EvidenceStore, run_id: str, result: TestResult) -> str | None:
    if result.evidence is None:
        return None
    path = store.write(run_id, result.test_id, result.evidence.model_dump(mode="json"))
    resolved = Path(path)
    root = store.root
    try:
        return str(resolved.resolve().relative_to(root.resolve())).replace("\\", "/")
    except ValueError:
        return path


def latest_outcome_for_test(session: Session, project_id: int, test_key: str) -> str | None:
    row = session.execute(
        select(RunResult.outcome)
        .join(Run, RunResult.run_id == Run.id)
        .where(Run.project_id == project_id, RunResult.test_key == test_key)
        .order_by(Run.started_at.desc(), Run.id.desc())
        .limit(1)
    ).first()
    return str(row[0]) if row else None


def outcome_rank(outcome: str | None) -> int:
    """Failed results sort first so the worst news is always visible."""
    if outcome == TestOutcome.FAILED.value:
        return 0
    if outcome == TestOutcome.NOT_RUN.value:
        return 1
    if outcome == TestOutcome.PASSED.value:
        return 2
    return 3
