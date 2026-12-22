"""Brick 2 acceptance gate: one durable run through Temporal, end to end.

Run with ``python scripts/brick2_gate.py`` from the repository root (CI runs
it as a named gate step). It proves the brick's headline promise without
pytest: an HTTP request to the control API starts a real Temporal workflow,
the workflow runs every planned test exactly once against the local sample
API, and the run lands in the database with audit proof and evidence.

What it asserts (acceptance G1/G5/G6/G7/G10):

- the durable run's summary and plan hash equal the Brick 1 CLI report for
  the same target (two fresh sample servers, so state cannot leak);
- exactly one run row exists for the workflow id the API issued;
- ``run.started`` and ``run.completed`` audit events name that workflow id;
- every executed result carries request/response evidence (rule 7).

Docker-free by design: the SDK's time-skipping test server is spawned
in-process (binaries auto-download on first use, then cache).
"""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import time
import uuid
from pathlib import Path
from typing import Any

# Isolate before any qa_platform import touches settings: the gate needs a
# fresh database so "exactly one run row" is meaningful even when other
# gates already wrote to ./data.
_GATE_DATA = Path("reports/brick2-data").resolve()
shutil.rmtree(_GATE_DATA, ignore_errors=True)
os.environ["QA_DATA_DIR"] = str(_GATE_DATA)

# One task queue for both the API (which reads it when starting the workflow)
# and the worker below — a mismatch leaves the workflow RUNNING forever.
_QUEUE = f"brick2-gate-{uuid.uuid4().hex[:8]}"
os.environ["QA_TEMPORAL_TASK_QUEUE"] = _QUEUE

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import func, select  # noqa: E402
from temporalio.contrib.pydantic import pydantic_data_converter  # noqa: E402
from temporalio.testing import WorkflowEnvironment  # noqa: E402
from temporalio.worker import Worker  # noqa: E402

from qa_platform import audit  # noqa: E402
from qa_platform.control_api import create_app  # noqa: E402
from qa_platform.db_models import Run, RunResult  # noqa: E402
from qa_platform.service import demo_server, run_check  # noqa: E402
from qa_platform.storage import get_tenant, new_session  # noqa: E402
from qa_platform.workflows.activities import ALL_ACTIVITIES  # noqa: E402
from qa_platform.workflows.run_check import RunCheckWorkflow  # noqa: E402

_COMPLETION_TIMEOUT_SECONDS = 120.0


def _stored_run(run_id: str) -> Run | None:
    session = new_session()
    try:
        return session.scalar(select(Run).where(Run.id == run_id))
    finally:
        session.close()


async def _await_run(run_id: str, client: Any) -> Run:
    deadline = time.monotonic() + _COMPLETION_TIMEOUT_SECONDS
    while True:
        run = _stored_run(run_id)
        if run is not None:
            return run
        if time.monotonic() > deadline:
            # Diagnose instead of hanging: report what Temporal knows about
            # the execution (a failed workflow persists no run row).
            try:
                description = await client.get_workflow_handle(run_id).describe()
                status = str(description.status)
            except Exception as exc:  # noqa: BLE001 - diagnostics only
                status = f"describe failed: {exc}"
            raise AssertionError(
                f"durable run {run_id} did not complete within "
                f"{_COMPLETION_TIMEOUT_SECONDS:.0f}s (workflow status: {status})"
            )
        await asyncio.sleep(0.2)


async def _durable_gate(base_url: str, expected: object) -> str:
    """Start the API with a real Temporal client and drive one durable run."""
    env = await WorkflowEnvironment.start_time_skipping(
        data_converter=pydantic_data_converter
    )
    try:
        async with Worker(
            env.client,
            task_queue=_QUEUE,
            workflows=[RunCheckWorkflow],
            activities=ALL_ACTIVITIES,
        ):
            app = create_app(temporal_client=env.client)
            with TestClient(app) as client:
                response = client.post(
                    "/api/projects/sample-orders/durable-runs",
                    json={"base_url": base_url, "environment": "test"},
                    headers={"X-Actor": "brick2-gate"},
                )
                assert response.status_code == 202, response.text
                run_id = response.json()["run_id"]

            run = await _await_run(run_id, env.client)
            assert run.summary_total == expected.summary.total, run.summary_total  # type: ignore[attr-defined]
            assert run.summary_passed == expected.summary.passed  # type: ignore[attr-defined]
            assert run.summary_failed == expected.summary.failed  # type: ignore[attr-defined]
            assert run.summary_not_run == expected.summary.not_run  # type: ignore[attr-defined]
            assert run.plan_hash == expected.plan_hash  # type: ignore[attr-defined]
    finally:
        await env.shutdown()
    return run_id


def _assert_audit_and_evidence(run_id: str) -> None:
    session = new_session()
    try:
        runs = session.scalar(select(func.count()).select_from(Run))
        assert runs == 1, f"expected exactly one stored run, found {runs}"

        tenant = get_tenant(session, "default")
        assert tenant is not None, "default tenant missing"
        actions = {
            event.action
            for event in audit.list_events(
                session, tenant_id=tenant.id, entity_id=run_id
            )
        }
        assert audit.RUN_STARTED in actions, f"missing {audit.RUN_STARTED}: {actions}"
        assert audit.RUN_COMPLETED in actions, f"missing {audit.RUN_COMPLETED}: {actions}"

        rows = list(
            session.scalars(select(RunResult).where(RunResult.run_id == run_id)).all()
        )
        assert rows, "durable run stored no results"
        executed = [row for row in rows if row.outcome in ("passed", "failed")]
        assert executed, "durable run executed nothing"
        without_proof = [row.test_key for row in executed if not row.evidence_path]
        assert not without_proof, f"results without request/response proof: {without_proof}"
    finally:
        session.close()


def main() -> int:
    # Two fresh sample servers: the buggy demo mutates its own in-memory state
    # (that is one of the planted bugs), so a second run against the same
    # server would not be the same target as the baseline.
    with demo_server(fixed=False) as baseline_url:
        baseline = run_check(baseline_url, output_dir=Path("reports/brick2-gate-baseline"))
    with demo_server(fixed=False) as durable_url:
        run_id = asyncio.run(_durable_gate(durable_url, baseline))

    _assert_audit_and_evidence(run_id)
    print(
        "durable-run gate OK:",
        run_id,
        f"total={baseline.summary.total}",
        f"passed={baseline.summary.passed}",
        f"failed={baseline.summary.failed}",
        f"not_run={baseline.summary.not_run}",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
