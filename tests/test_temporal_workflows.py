"""Durable run-check workflow tests (Brick 2, Step C).

Runs against Temporal's time-skipping test server: workflow timers are
fast-forwarded while activities execute for real against a local target API
on 127.0.0.1. The gates covered here:

- parity: a durable run stores exactly the plan hash and outcomes the Brick
  0/1 CLI computes for the same target, in exactly one run row;
- G3/G4: every planned test executes exactly once — never retried;
- deterministic policy blocks: destructive work in PRODUCTION becomes NOT
  RUN with the policy reason and never reaches the target;
- operator cancellation: every planned test is recorded, never dropped;
- fail-fast planning: an unreachable target fails after a single attempt.

Approval-wait tests live in ``test_workflow_approvals_e2e.py`` because the
time-skipping server would fast-forward straight past the approval TTL.
"""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel
from sqlalchemy import func, select
from temporalio import activity
from temporalio.client import WorkflowFailureError
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from qa_platform import audit
from qa_platform.db_models import Run, RunResult
from qa_platform.models import EnvironmentKind, TestPlan, TestResult
from qa_platform.service import demo_server, run_check
from qa_platform.storage import get_tenant, session_scope
from qa_platform.workflows import activities as activities_module
from qa_platform.workflows.contracts import ExecuteTestRequest, RunStartRequest
from qa_platform.workflows.run_check import RunCheckWorkflow


def _swap(activities: list[Any], old: Any, new: Any) -> list[Any]:
    """Replace one registered activity with a test-local wrapper of the same name."""
    return [new if item is old else item for item in activities]


@contextmanager
def _local_app(app: FastAPI) -> Iterator[str]:
    """Serve a test-local FastAPI app on a free 127.0.0.1 port (Brick 0 rule)."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = int(probe.getsockname()[1])
    base_url = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
    )
    thread = threading.Thread(target=_serve, args=(server,), daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() >= deadline:
            raise AssertionError("test-local app did not start in time")
        time.sleep(0.05)
    try:
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def _serve(server: uvicorn.Server) -> None:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(server.serve())
    finally:
        loop.close()


class RefundRequest(BaseModel):
    """Request body so the planner produces a real write test for POST /refunds."""

    order_id: int
    reason: str


def _refunds_app() -> FastAPI:
    """A minimal target whose POST /refunds is destructive (policy: block in prod)."""
    app = FastAPI(title="Refunds API", version="1.0.0")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/refunds")
    def create_refund(payload: RefundRequest) -> dict[str, str]:
        return {"status": "queued"}

    return app


async def _run_durable(
    base_url: str,
    environment: EnvironmentKind,
    *,
    activities: list[Any],
    workflow_id: str | None = None,
    start_signal: str | None = None,
    approval_ttl_seconds: int = 1800,
) -> tuple[Any, str]:
    """Start one durable run on the time-skipping test server and await its result."""
    identifier = workflow_id or str(uuid.uuid4())
    queue = f"test-{uuid.uuid4().hex[:8]}"
    request = RunStartRequest(
        workflow_run_id=identifier,
        tenant_slug="default",
        project_key="sample-orders",
        base_url=base_url,
        environment=environment,
        approval_ttl_seconds=approval_ttl_seconds,
        started_by="pytest",
    )
    env = await WorkflowEnvironment.start_time_skipping(
        data_converter=pydantic_data_converter
    )
    async with env:
        async with Worker(
            env.client,
            task_queue=queue,
            workflows=[RunCheckWorkflow],
            activities=activities,
        ):
            handle = await env.client.start_workflow(
                RunCheckWorkflow.run,
                request,
                id=identifier,
                task_queue=queue,
                start_signal=start_signal,
            )
            result = await handle.result()
    return result, identifier


def _chain(error: BaseException) -> list[BaseException]:
    """Walk an exception and its causes (no cycles) for assertions."""
    chain: list[BaseException] = []
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        nested = current.__cause__ or getattr(current, "cause", None)
        current = nested if isinstance(nested, BaseException) else None
    return chain


def _counting_execute_test(attempts: dict[str, int]) -> Callable[..., Any]:
    @activity.defn(name="execute_test")
    async def counting(request: ExecuteTestRequest) -> TestResult:
        attempts[request.test.id] = attempts.get(request.test.id, 0) + 1
        return await activities_module.execute_test(request)

    return counting


def test_durable_run_matches_the_cli_report(tmp_path: Path) -> None:
    """G10 parity: same target → same plan hash, same outcomes, exactly one run.

    Each run gets its own fresh demo server: the buggy sample API mutates its
    in-memory state (that is one of the planted bugs), so two runs against one
    server would compare different targets.
    """
    with demo_server(fixed=False) as baseline_url:
        baseline = run_check(baseline_url, output_dir=tmp_path / "report")
    with demo_server(fixed=False) as durable_url:
        result, workflow_id = asyncio.run(
            _run_durable(
                durable_url, EnvironmentKind.TEST, activities=activities_module.ALL_ACTIVITIES
            )
        )

    assert (
        baseline.summary.total,
        baseline.summary.passed,
        baseline.summary.failed,
        baseline.summary.not_run,
    ) == (11, 8, 3, 0)
    assert result.summary == baseline.summary
    assert result.run_id == workflow_id

    with session_scope() as session:
        runs = list(session.scalars(select(Run)).all())
        assert len(runs) == 1, "a durable run must persist exactly one run row"
        run = runs[0]
        assert run.id == workflow_id
        assert run.plan_hash == baseline.plan_hash

        rows = list(session.scalars(select(RunResult).where(RunResult.run_id == run.id)).all())
        stored = {row.test_key: row.outcome for row in rows}
        expected = {item.test_id: item.outcome.value for item in baseline.results}
        assert stored == expected, "durable outcomes must equal the Brick 1 report"

        tenant = get_tenant(session, "default")
        assert tenant is not None
        actions = [
            event.action
            for event in audit.list_events(session, tenant_id=tenant.id, entity_id=workflow_id)
        ]
        assert audit.RUN_STARTED in actions
        assert audit.RUN_COMPLETED in actions


def test_g4_every_planned_test_executes_exactly_once() -> None:
    """G3/G4: no test is ever retried — each activity attempt count stays at 1."""
    attempts: dict[str, int] = {}
    counting = _counting_execute_test(attempts)
    plan = _swap(activities_module.ALL_ACTIVITIES, activities_module.execute_test, counting)

    with demo_server(fixed=False) as base_url:
        result, _workflow_id = asyncio.run(
            _run_durable(base_url, EnvironmentKind.TEST, activities=plan)
        )

    assert attempts, "expected the demo run to execute tests"
    retried = {test_id: count for test_id, count in attempts.items() if count != 1}
    assert not retried, f"tests were executed more than once: {retried}"
    assert len(attempts) == result.executed

    with session_scope() as session:
        rows = list(session.scalars(select(RunResult)).all())
    executed_ids = {row.test_key for row in rows if row.outcome in ("passed", "failed")}
    assert set(attempts) == executed_ids


def test_policy_blocked_in_production_never_reaches_the_target() -> None:
    """Deterministic policy: destructive work in PRODUCTION is NOT RUN, with proof."""
    attempts: dict[str, int] = {}
    counting = _counting_execute_test(attempts)
    plan = _swap(activities_module.ALL_ACTIVITIES, activities_module.execute_test, counting)

    with _local_app(_refunds_app()) as base_url:
        result, workflow_id = asyncio.run(
            _run_durable(base_url, EnvironmentKind.PRODUCTION, activities=plan)
        )

    assert result.blocked >= 1, "POST /refunds in production must be blocked"
    assert result.executed == len(attempts)

    with session_scope() as session:
        runs = list(session.scalars(select(Run)).all())
        assert len(runs) == 1
        rows = list(session.scalars(select(RunResult).where(RunResult.run_id == runs[0].id)).all())
        assert result.summary.total == len(rows), "every planned test must have a result"

        blocked_rows = [
            row
            for row in rows
            if (row.reason or "").startswith("blocked by the deterministic risk policy")
        ]
        assert len(blocked_rows) == result.blocked
        for row in blocked_rows:
            assert row.outcome == "not_run"
            assert row.test_key not in attempts, "a blocked test must never be executed"

        tenant = get_tenant(session, "default")
        assert tenant is not None
        events = audit.list_events(
            session,
            tenant_id=tenant.id,
            action=audit.POLICY_BLOCKED,
            entity_id=workflow_id,
        )
        assert len(events) == result.blocked
        event_test_ids = {json.loads(event.detail_json)["test_id"] for event in events}
        assert event_test_ids == {row.test_key for row in blocked_rows}


def test_operator_cancel_records_every_test_as_not_run() -> None:
    """Cancellation is signalled with the start (deterministic): zero executions."""
    with demo_server(fixed=False) as base_url:
        result, workflow_id = asyncio.run(
            _run_durable(
                base_url,
                EnvironmentKind.TEST,
                activities=activities_module.ALL_ACTIVITIES,
                start_signal="cancel",
            )
        )

    assert result.executed == 0, "a cancelled run must not execute any test"
    assert result.summary.total > 0
    assert result.summary.not_run == result.summary.total

    with session_scope() as session:
        runs = list(session.scalars(select(Run)).all())
        assert len(runs) == 1
        assert runs[0].id == workflow_id
        rows = list(session.scalars(select(RunResult).where(RunResult.run_id == workflow_id)).all())
        assert len(rows) == result.summary.total
        for row in rows:
            assert row.outcome == "not_run"
            assert "cancelled" in row.reason, f"missing cancel reason: {row.reason}"


def test_unreachable_target_fails_after_a_single_attempt() -> None:
    """A broken target is a deterministic failure: non-retryable, no run row."""
    attempts = {"build_plan": 0}

    @activity.defn(name="build_plan")
    async def counting_build_plan(request: RunStartRequest) -> TestPlan:
        attempts["build_plan"] += 1
        return await activities_module.build_plan(request)

    plan = _swap(activities_module.ALL_ACTIVITIES, activities_module.build_plan, counting_build_plan)
    workflow_id = str(uuid.uuid4())

    with pytest.raises(WorkflowFailureError) as excinfo:
        asyncio.run(
            _run_durable(
                "http://127.0.0.1:1",
                EnvironmentKind.TEST,
                activities=plan,
                workflow_id=workflow_id,
            )
        )

    chain = _chain(excinfo.value)
    assert any(
        isinstance(item, ApplicationError) and item.non_retryable for item in chain
    ), f"expected a non-retryable failure, got: {chain}"
    assert any("Could not read the OpenAPI spec" in str(item) for item in chain), [
        str(item) for item in chain
    ]
    assert attempts["build_plan"] == 1, "planning must not be retried against a broken target"

    with session_scope() as session:
        assert session.scalar(select(func.count()).select_from(Run)) == 0
        tenant = get_tenant(session, "default")
        assert tenant is not None
        started = audit.list_events(
            session, tenant_id=tenant.id, action=audit.RUN_STARTED, entity_id=workflow_id
        )
        assert len(started) == 1, "the failed run must still be traceable in the audit trail"
