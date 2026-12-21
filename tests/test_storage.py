from __future__ import annotations

from pathlib import Path

from sqlalchemy import func, select

from qa_platform.db_models import Project, Run, RunResult, Tenant, TestCaseRow
from qa_platform.service import persist_report, run_demo
from qa_platform.storage import get_tenant, init_database, reset_engine, session_scope


def test_init_database_seeds_tenant_and_project() -> None:
    init_database()
    with session_scope() as session:
        tenant = get_tenant(session, "default")
        assert tenant is not None
        project = session.scalar(
            select(Project).where(Project.tenant_id == tenant.id, Project.key == "sample-orders")
        )
        assert project is not None
        assert project.name == "Sample Orders API"


def test_persisted_run_survives_an_engine_restart(tmp_path: Path) -> None:
    report = run_demo(fixed=False, output_dir=tmp_path / "report")
    run_id = persist_report(report)

    # Simulate a process restart: drop the cached engine and open a new one.
    reset_engine()

    with session_scope() as session:
        run = session.get(Run, run_id)
        assert run is not None
        assert run.summary_failed == 3
        assert run.summary_total == 11
        assert run.plan_hash == report.plan_hash
        results = session.scalars(select(RunResult).where(RunResult.run_id == run_id)).all()
        assert len(results) == 11
        assert sum(1 for r in results if r.outcome == "failed") == 3
        assert all(r.evidence_path for r in results if r.outcome == "failed")


def test_run_results_keep_request_and_response_evidence(tmp_path: Path) -> None:
    report = run_demo(fixed=False, output_dir=tmp_path / "report")
    run_id = persist_report(report)

    with session_scope() as session:
        failed = session.scalars(
            select(RunResult).where(
                RunResult.run_id == run_id, RunResult.outcome == "failed"
            )
        ).all()
        assert failed
        for row in failed:
            assert row.evidence_path
            path = Path(row.evidence_path)
            if not path.is_absolute():
                from qa_platform.settings import evidence_dir

                path = evidence_dir() / path
            assert path.is_file(), row.evidence_path
            assert row.reason


def test_test_catalogue_is_reused_across_runs(tmp_path: Path) -> None:
    first = run_demo(fixed=False, output_dir=tmp_path / "r1")
    second = run_demo(fixed=True, output_dir=tmp_path / "r2")
    persist_report(first)
    persist_report(second)

    reset_engine()
    with session_scope() as session:
        count = session.scalar(select(func.count()).select_from(TestCaseRow))
        assert count == 11, "the same planned tests must not duplicate the catalogue"
        runs = session.scalar(select(func.count()).select_from(Run))
        assert runs == 2


def test_default_tenant_is_the_only_seeded_tenant() -> None:
    init_database()
    with session_scope() as session:
        slugs = session.scalars(select(Tenant.slug)).all()
        assert slugs == ["default"]
