"""Approval-gate and worker-restart end-to-end tests (Brick 2, Step C).

Unlike the time-skipping tests, these run against Temporal's real local dev
server, because the gates are about *real waiting*:

- a named human's approval lets a gated test execute (G1);
- a rejected approval records NOT RUN with a reason — never executed (G1/G2);
- G7: worker A is stopped while the run is parked at the approval gate; the
  workflow survives (still RUNNING with no worker), and worker B finishes it.

The database is the source of truth for every decision: tests decide through
the same ``approvals.decide_approval`` path the control API uses, then send
the signal purely as a wake-up.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

from sqlalchemy import select
from temporalio.client import WorkflowExecutionStatus
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from qa_platform import approvals
from qa_platform.db_models import Approval, Run, RunResult
from qa_platform.models import EnvironmentKind
from qa_platform.service import demo_server
from qa_platform.storage import get_tenant, init_database, session_scope
from qa_platform.workflows.activities import ALL_ACTIVITIES
from qa_platform.workflows.contracts import ApprovalSignal, RunStartRequest
from qa_platform.workflows.run_check import RunCheckWorkflow

_ACTOR = "carol"
_DEADLINE_SECONDS = 120


def _request(base_url: str, workflow_id: str) -> RunStartRequest:
    # STAGING: writes require approval, reads run freely — the demo target then
    # exercises the approval gate without any production blocking.
    return RunStartRequest(
        workflow_run_id=workflow_id,
        tenant_slug="default",
        project_key="sample-orders",
        base_url=base_url,
        environment=EnvironmentKind.STAGING,
        approval_ttl_seconds=300,
        started_by="pytest",
    )


def _pending_ids(workflow_id: str) -> list[str]:
    with session_scope() as session:
        rows = session.scalars(
            select(Approval).where(
                Approval.workflow_run_id == workflow_id,
                Approval.status == approvals.ApprovalStatus.PENDING,
            )
        ).all()
        return [row.id for row in rows]


def _decide_pending(workflow_id: str, *, approve: bool, actor: str) -> list[str]:
    """Decide every pending approval of this run through the real lifecycle."""
    decided: list[str] = []
    with session_scope() as session:
        tenant = get_tenant(session, "default")
        assert tenant is not None
        pending = session.scalars(
            select(Approval).where(
                Approval.workflow_run_id == workflow_id,
                Approval.status == approvals.ApprovalStatus.PENDING,
            )
        ).all()
        for approval in pending:
            approvals.decide_approval(
                session,
                approval_id=approval.id,
                tenant_id=tenant.id,
                approved=approve,
                actor=actor,
                reason="e2e decision",
            )
            decided.append(approval.id)
    return decided


async def _drive(handle: Any, workflow_id: str, *, approve: bool) -> Any:
    """Decide pending approvals (DB first, signal as wake-up) until the run ends."""
    result_task = asyncio.ensure_future(handle.result())
    deadline = time.monotonic() + _DEADLINE_SECONDS
    try:
        while not result_task.done():
            for approval_id in _decide_pending(workflow_id, approve=approve, actor=_ACTOR):
                await handle.signal(
                    "approval_decision",
                    ApprovalSignal(
                        approval_id=approval_id,
                        approved=approve,
                        actor=_ACTOR,
                        reason="e2e decision",
                    ),
                )
            if time.monotonic() > deadline:
                raise AssertionError("durable run did not finish before the deadline")
            await asyncio.sleep(0.2)
        return await result_task
    except BaseException:
        result_task.cancel()
        raise


async def _run_with_approval(base_url: str, *, approve: bool) -> tuple[Any, str]:
    """Run the demo target in STAGING from start to finish, deciding approvals."""
    init_database()  # the helpers below read the database before any activity does
    workflow_id = str(uuid.uuid4())
    queue = f"approval-{uuid.uuid4().hex[:8]}"
    env = await WorkflowEnvironment.start_local(data_converter=pydantic_data_converter)
    try:
        async with Worker(
            env.client,
            task_queue=queue,
            workflows=[RunCheckWorkflow],
            activities=ALL_ACTIVITIES,
        ):
            handle = await env.client.start_workflow(
                RunCheckWorkflow.run,
                _request(base_url, workflow_id),
                id=workflow_id,
                task_queue=queue,
            )
            result = await _drive(handle, workflow_id, approve=approve)
    finally:
        await env.shutdown()
    return result, workflow_id


def test_named_human_approval_lets_the_run_execute() -> None:
    with demo_server(fixed=False) as base_url:
        result, workflow_id = asyncio.run(_run_with_approval(base_url, approve=True))

    assert result.approval_required >= 1, "STAGING writes must require approval"
    assert result.summary.not_run == 0, "an approved run has no NOT RUN tests"
    assert result.executed == result.summary.total

    with session_scope() as session:
        rows = list(
            session.scalars(
                select(Approval).where(Approval.workflow_run_id == workflow_id)
            ).all()
        )
        assert rows, "the workflow must have requested approvals"
        for row in rows:
            assert row.status == approvals.ApprovalStatus.APPROVED
            assert row.decided_by == _ACTOR, "decisions must name a human"

        stored = list(
            session.scalars(
                select(RunResult).where(RunResult.run_id == workflow_id)
            ).all()
        )
        assert stored
        assert all(row.outcome in ("passed", "failed") for row in stored)
        assert session.scalar(select(Run).where(Run.id == workflow_id)) is not None


def test_rejected_approval_records_not_run_and_never_executes() -> None:
    with demo_server(fixed=False) as base_url:
        result, workflow_id = asyncio.run(_run_with_approval(base_url, approve=False))

    assert result.approval_required >= 1
    assert result.summary.not_run == result.approval_required
    assert result.executed == result.summary.total - result.summary.not_run

    with session_scope() as session:
        rows = list(
            session.scalars(
                select(Approval).where(Approval.workflow_run_id == workflow_id)
            ).all()
        )
        assert rows
        for row in rows:
            assert row.status == approvals.ApprovalStatus.REJECTED
            assert row.decided_by == _ACTOR

        stored = list(
            session.scalars(
                select(RunResult).where(RunResult.run_id == workflow_id)
            ).all()
        )
        rejected = [row for row in stored if row.outcome == "not_run"]
        assert len(rejected) == result.approval_required
        for row in rejected:
            assert "approval not granted" in (row.reason or ""), row.reason
        # The gated tests produced no proof because they never ran (rule 6/7).
        assert all(row.evidence_path is None for row in rejected)


async def _restart_scenario(base_url: str) -> tuple[Any, str]:
    """Worker A dies parked at the gate; worker B finishes the same run."""
    init_database()  # the helpers below read the database before any activity does
    workflow_id = str(uuid.uuid4())
    queue = f"restart-{uuid.uuid4().hex[:8]}"
    env = await WorkflowEnvironment.start_local(data_converter=pydantic_data_converter)
    try:
        async with Worker(
            env.client,
            task_queue=queue,
            workflows=[RunCheckWorkflow],
            activities=ALL_ACTIVITIES,
        ):
            handle = await env.client.start_workflow(
                RunCheckWorkflow.run,
                _request(base_url, workflow_id),
                id=workflow_id,
                task_queue=queue,
            )
            # Wait until the workflow parks at the approval gate.
            deadline = time.monotonic() + _DEADLINE_SECONDS
            while not _pending_ids(workflow_id):
                if time.monotonic() > deadline:
                    raise AssertionError("workflow never reached the approval gate")
                await asyncio.sleep(0.1)
            # Give the workflow one beat to finish its task and start waiting.
            await asyncio.sleep(1.0)

        # Worker A is fully stopped while the workflow waits for a human.
        description = await handle.describe()
        assert description.status == WorkflowExecutionStatus.RUNNING

        # Worker B takes over the same queue and finishes the run.
        async with Worker(
            env.client,
            task_queue=queue,
            workflows=[RunCheckWorkflow],
            activities=ALL_ACTIVITIES,
        ):
            result = await _drive(handle, workflow_id, approve=True)
    finally:
        await env.shutdown()
    return result, workflow_id


def test_g7_worker_restart_resumes_a_run_parked_at_the_approval_gate() -> None:
    with demo_server(fixed=False) as base_url:
        result, workflow_id = asyncio.run(_restart_scenario(base_url))

    # The run completed only because the workflow state outlived worker A.
    assert result.run_id == workflow_id
    assert result.approval_required >= 1
    assert result.summary.not_run == 0
    assert result.executed == result.summary.total

    with session_scope() as session:
        assert session.scalar(select(Run).where(Run.id == workflow_id)) is not None
        parked = list(
            session.scalars(
                select(Approval).where(Approval.workflow_run_id == workflow_id)
            ).all()
        )
        assert parked
        assert all(
            row.status == approvals.ApprovalStatus.APPROVED and row.decided_by == _ACTOR
            for row in parked
        )
