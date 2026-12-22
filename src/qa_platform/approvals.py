"""Human approval lifecycle for durable runs.

An approval is requested idempotently by the workflow, decided by a named
human through the control API (never an LLM), and consumed only if every
binding still matches:

- status must be ``approved``
- not expired at execution time
- same target URL, environment and plan hash that were approved

Every lookup is tenant-scoped: a tenant can neither see nor decide another
tenant's approvals (acceptance G2, G8).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .db_models import Approval
from .errors import CheckerError

DEFAULT_TTL = timedelta(minutes=30)


class ApprovalStatus:
    """Lifecycle states of an approval (plain strings, stored in ``status``)."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


def _now(clock: Callable[[], datetime] | None) -> datetime:
    value = clock() if clock is not None else datetime.now(UTC)
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _aware(value: datetime) -> datetime:
    """SQLite drops tzinfo on storage; normalize before any comparison."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def request_approval(
    session: Session,
    *,
    tenant_id: int,
    project_id: int,
    workflow_run_id: str,
    test_key: str,
    target_url: str,
    environment: str,
    plan_hash: str,
    requested_by: str = audit.ACTOR_WORKER,
    ttl: timedelta = DEFAULT_TTL,
    clock: Callable[[], datetime] | None = None,
) -> Approval:
    """Create (or return) the pending approval for one test of one workflow run.

    Idempotent by ``(workflow_run_id, test_key)``: replaying the activity that
    requests approval must never create a second approval.
    """
    existing = session.scalar(
        select(Approval).where(
            Approval.workflow_run_id == workflow_run_id,
            Approval.test_key == test_key,
        )
    )
    if existing is not None:
        return existing

    now = _now(clock)
    approval = Approval(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        project_id=project_id,
        workflow_run_id=workflow_run_id,
        test_key=test_key,
        target_url=target_url,
        environment=environment,
        plan_hash=plan_hash,
        status=ApprovalStatus.PENDING,
        requested_at=now,
        expires_at=now + ttl,
        requested_by=requested_by,
    )
    session.add(approval)
    session.flush()
    audit.record_event(
        session,
        tenant_id=tenant_id,
        action=audit.APPROVAL_REQUESTED,
        entity_type="approval",
        entity_id=approval.id,
        actor=requested_by,
        detail={"test_key": test_key, "plan_hash": plan_hash, "expires_at": now + ttl},
    )
    return approval


def get_approval(
    session: Session, *, approval_id: str, tenant_id: int
) -> Approval | None:
    """Fetch an approval only within the caller's tenant (cross-tenant → None)."""
    return session.scalar(
        select(Approval).where(
            Approval.id == approval_id, Approval.tenant_id == tenant_id
        )
    )


def decide_approval(
    session: Session,
    *,
    approval_id: str,
    tenant_id: int,
    approved: bool,
    actor: str,
    reason: str = "",
    clock: Callable[[], datetime] | None = None,
) -> Approval:
    """Record a human decision. Requires a named actor — never anonymous, never an LLM."""
    if not actor.strip():
        raise CheckerError("An approval decision requires a named human actor.")

    approval = get_approval(session, approval_id=approval_id, tenant_id=tenant_id)
    if approval is None:
        raise CheckerError("Approval not found.")
    if approval.status != ApprovalStatus.PENDING:
        raise CheckerError(f"Approval is already {approval.status}.")

    now = _now(clock)
    if now >= _aware(approval.expires_at):
        approval.status = ApprovalStatus.EXPIRED
        approval.decided_at = now
        session.flush()
        audit.record_event(
            session,
            tenant_id=tenant_id,
            action=audit.APPROVAL_EXPIRED,
            entity_type="approval",
            entity_id=approval.id,
            detail={"reason": "decided after expiry"},
        )
        raise CheckerError("Approval expired before a decision was recorded.")

    approval.status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
    approval.decided_at = now
    approval.decided_by = actor
    approval.decision_reason = reason
    session.flush()
    audit.record_event(
        session,
        tenant_id=tenant_id,
        action=audit.APPROVAL_DECIDED,
        entity_type="approval",
        entity_id=approval.id,
        actor=actor,
        detail={"approved": approved, "reason": reason, "test_key": approval.test_key},
    )
    return approval


def approval_is_valid(
    approval: Approval,
    *,
    target_url: str,
    environment: str,
    plan_hash: str,
    clock: Callable[[], datetime] | None = None,
) -> tuple[bool, str]:
    """Check every binding before an approved test may execute (acceptance G2)."""
    if approval.status == ApprovalStatus.PENDING:
        # A pending approval past its expiry is treated as expired.
        if _now(clock) >= _aware(approval.expires_at):
            return False, "approval expired"
        return False, "approval is still pending"
    if approval.status == ApprovalStatus.REJECTED:
        return False, "approval was rejected"
    if approval.status == ApprovalStatus.EXPIRED:
        return False, "approval expired"
    if approval.status != ApprovalStatus.APPROVED:
        return False, f"unexpected approval status {approval.status}"

    if _now(clock) >= _aware(approval.expires_at):
        return False, "approval expired"
    if approval.target_url != target_url:
        return False, "target changed since approval"
    if approval.environment != environment:
        return False, "environment changed since approval"
    if approval.plan_hash != plan_hash:
        return False, "plan changed since approval"
    return True, "approved"


def expire_due_approvals(
    session: Session,
    *,
    clock: Callable[[], datetime] | None = None,
) -> int:
    """Flip stale pending approvals to expired. Returns how many were expired."""
    now = _now(clock)
    stale = list(
        session.scalars(
            select(Approval).where(
                Approval.status == ApprovalStatus.PENDING,
                Approval.expires_at <= now,
            )
        )
    )
    for approval in stale:
        approval.status = ApprovalStatus.EXPIRED
        approval.decided_at = now
        audit.record_event(
            session,
            tenant_id=approval.tenant_id,
            action=audit.APPROVAL_EXPIRED,
            entity_type="approval",
            entity_id=approval.id,
            detail={"reason": "ttl elapsed"},
        )
    session.flush()
    return len(stale)
