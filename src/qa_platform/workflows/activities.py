"""Idempotent activities for the durable run-check workflow (Brick 2, Step C).

Every activity may run again after a worker restart without changing the
outcome: run start, approval request and final persistence all consult the
database first. Only ``execute_test`` calls the target API, and it is
scheduled with ``maximum_attempts=1`` so a failed test is never retried
(acceptance G3/G4).

Failure policy is deliberate and two-sided:

- deterministic planning failures (unreachable target, bad OpenAPI document)
  are raised as non-retryable ``ApplicationError`` — retrying a broken target
  cannot help, so the run fails fast and honestly;
- unexpected infrastructure errors (database blips) are left retryable under
  the workflow's bounded backoff policy.

Blocking work (database, HTTP) runs in ``asyncio.to_thread`` so the activity
thread stays available for heartbeats and cancellation.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session
from temporalio import activity
from temporalio.exceptions import ApplicationError

from .. import approvals, audit
from ..db_models import AuditEvent, Project, Run, Tenant
from ..errors import CheckerError
from ..models import RunSummary, TestPlan, TestResult
from ..persistence import persist_run
from ..reporting import build_report
from ..runner import execute_case
from ..service import plan_from_spec
from ..storage import get_tenant, init_database, new_session, session_scope
from .contracts import (
    ApprovalCheck,
    ApprovalRequest,
    ApprovalState,
    ApprovalVerdict,
    ExecuteTestRequest,
    FinalizeRunRequest,
    FinalizeRunResult,
    RunContext,
    RunStartRequest,
)


def _require_tenant_project(
    session: Session, tenant_slug: str, project_key: str
) -> tuple[Tenant, Project]:
    """Resolve tenancy for an activity or fail deterministically (non-retryable)."""
    tenant = get_tenant(session, tenant_slug)
    if tenant is None:
        raise CheckerError(f"Unknown tenant: {tenant_slug}")
    project = session.scalar(
        select(Project).where(Project.tenant_id == tenant.id, Project.key == project_key)
    )
    if project is None:
        raise CheckerError(f"Unknown project: {project_key}")
    return tenant, project


@activity.defn(name="record_run_started")
async def record_run_started(request: RunStartRequest) -> RunContext:
    """Append the ``run.started`` audit event exactly once (idempotent).

    The event doubles as the tenant proof for the cancel endpoint: only the
    tenant that started a workflow may signal it.
    """

    def _work() -> RunContext:
        init_database()
        with session_scope() as session:
            tenant, project = _require_tenant_project(
                session, request.tenant_slug, request.project_key
            )
            if not request.workflow_run_id.strip():
                raise CheckerError("workflow_run_id is required.")
            already = session.scalar(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == tenant.id,
                    AuditEvent.action == audit.RUN_STARTED,
                    AuditEvent.entity_id == request.workflow_run_id,
                )
            )
            if already is None:
                audit.record_event(
                    session,
                    tenant_id=tenant.id,
                    action=audit.RUN_STARTED,
                    entity_type="workflow_run",
                    entity_id=request.workflow_run_id,
                    actor=request.started_by,
                    detail={
                        "project_key": project.key,
                        "base_url": request.base_url,
                        "environment": str(request.environment),
                        "kind": request.kind,
                    },
                )
            return RunContext(
                workflow_run_id=request.workflow_run_id,
                tenant_id=tenant.id,
                project_id=project.id,
                tenant_slug=tenant.slug,
                project_key=project.key,
            )

    try:
        return await asyncio.to_thread(_work)
    except CheckerError as exc:
        raise ApplicationError(str(exc), non_retryable=True) from exc


@activity.defn(name="build_plan")
async def build_plan(request: RunStartRequest) -> TestPlan:
    """Fetch the OpenAPI document and derive the deterministic plan (read-only).

    The plan is the same document the Brick 0 CLI would build for this target,
    so the plan hash binding approvals is stable across both paths.
    """
    try:
        return await asyncio.to_thread(plan_from_spec, request.base_url)
    except CheckerError as exc:
        raise ApplicationError(str(exc), non_retryable=True) from exc


@activity.defn(name="execute_test")
async def execute_test(request: ExecuteTestRequest) -> TestResult:
    """Execute exactly one planned test, exactly once.

    The activity itself never retries a result: the workflow schedules it
    with ``maximum_attempts=1`` (G3), and ``execute_case`` contains no retry
    loop either.
    """
    try:
        return await asyncio.to_thread(execute_case, request.test, request.base_url)
    except CheckerError as exc:
        raise ApplicationError(str(exc), non_retryable=True) from exc


@activity.defn(name="request_approval")
async def request_approval(request: ApprovalRequest) -> ApprovalState:
    """Create (or fetch) the pending approval for one test — idempotent per
    ``(workflow_run_id, test_key)``, so replaying after a restart never opens
    a second approval."""

    def _work() -> ApprovalState:
        init_database()
        with session_scope() as session:
            tenant, project = _require_tenant_project(
                session, request.tenant_slug, request.project_key
            )
            approval = approvals.request_approval(
                session,
                tenant_id=tenant.id,
                project_id=project.id,
                workflow_run_id=request.workflow_run_id,
                test_key=request.test_id,
                target_url=request.target_url,
                environment=str(request.environment),
                plan_hash=request.plan_hash,
                requested_by=request.requested_by,
                ttl=timedelta(seconds=request.ttl_seconds),
            )
            return ApprovalState(
                approval_id=approval.id,
                test_id=request.test_id,
                status=approval.status,
                expires_at=approval.expires_at.isoformat(),
                decided_by=approval.decided_by,
            )

    try:
        return await asyncio.to_thread(_work)
    except CheckerError as exc:
        raise ApplicationError(str(exc), non_retryable=True) from exc


@activity.defn(name="check_approval")
async def check_approval(request: ApprovalCheck) -> ApprovalVerdict:
    """Re-read the approval from the database and apply the G2 binding.

    The database decides — status, expiry, target, environment and plan hash
    must all still match. The signal that woke the workflow carries no verdict
    of its own, so a lost or forged signal can delay a run but never approve
    one.
    """

    def _work() -> ApprovalVerdict:
        init_database()
        session = new_session()
        try:
            tenant = get_tenant(session, request.tenant_slug)
            if tenant is None:
                return ApprovalVerdict(
                    approval_id=request.approval_id,
                    test_id=request.test_id,
                    status="missing",
                    valid=False,
                    reason="unknown tenant",
                )
            approval = approvals.get_approval(
                session, approval_id=request.approval_id, tenant_id=tenant.id
            )
            if approval is None:
                return ApprovalVerdict(
                    approval_id=request.approval_id,
                    test_id=request.test_id,
                    status="missing",
                    valid=False,
                    reason="approval not found",
                )
            valid, reason = approvals.approval_is_valid(
                approval,
                target_url=request.target_url,
                environment=str(request.environment),
                plan_hash=request.plan_hash,
            )
            return ApprovalVerdict(
                approval_id=approval.id,
                test_id=request.test_id,
                status=approval.status,
                valid=valid,
                reason=reason,
                decided_by=approval.decided_by,
            )
        finally:
            session.close()

    return await asyncio.to_thread(_work)


@activity.defn(name="finalize_run")
async def finalize_run(request: FinalizeRunRequest) -> FinalizeRunResult:
    """Persist the completed run, its results and its audit trail exactly once.

    Idempotent by run id: if the run row already exists (a replay after the
    worker died mid-persist), the stored summary is returned instead of
    writing a duplicate run or duplicate audit events.
    """

    def _work() -> FinalizeRunResult:
        init_database()
        with session_scope() as session:
            tenant, project = _require_tenant_project(
                session, request.tenant_slug, request.project_key
            )
            existing = session.scalar(select(Run).where(Run.id == request.workflow_run_id))
            if existing is not None:
                return FinalizeRunResult(
                    run_id=existing.id,
                    summary=RunSummary(
                        total=existing.summary_total,
                        passed=existing.summary_passed,
                        failed=existing.summary_failed,
                        not_run=existing.summary_not_run,
                    ),
                    already_persisted=True,
                )
            report = build_report(request.plan, request.results)
            run = persist_run(
                session, project, report, kind=request.kind, run_id=request.workflow_run_id
            )
            audit.record_event(
                session,
                tenant_id=tenant.id,
                action=audit.RUN_COMPLETED,
                entity_type="run",
                entity_id=run.id,
                actor=audit.ACTOR_WORKER,
                detail={
                    "summary": report.summary.model_dump(mode="json"),
                    "results": len(request.results),
                },
            )
            for decision in request.policy_decisions:
                audit.record_event(
                    session,
                    tenant_id=tenant.id,
                    action=audit.POLICY_BLOCKED,
                    entity_type="run",
                    entity_id=run.id,
                    actor=audit.ACTOR_WORKER,
                    detail=decision.model_dump(mode="json"),
                )
            return FinalizeRunResult(
                run_id=run.id, summary=report.summary, already_persisted=False
            )

    try:
        return await asyncio.to_thread(_work)
    except CheckerError as exc:
        raise ApplicationError(str(exc), non_retryable=True) from exc


#: Every activity the durable-run worker serves, in registration order.
ALL_ACTIVITIES: list[Callable[..., Any]] = [
    record_run_started,
    build_plan,
    execute_test,
    request_approval,
    check_approval,
    finalize_run,
]
