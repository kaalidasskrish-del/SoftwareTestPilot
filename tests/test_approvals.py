"""Approval lifecycle gates (acceptance G1, G2, G8, G9).

Approvals are bound to target + environment + plan hash + expiry and can
only be decided by a named human actor.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from qa_platform import approvals, audit
from qa_platform.approvals import (
    ApprovalStatus,
    approval_is_valid,
    decide_approval,
    request_approval,
)
from qa_platform.db_models import Approval, Project, Tenant
from qa_platform.errors import CheckerError
from qa_platform.settings import DEFAULT_PROJECT_KEY, DEFAULT_TENANT_SLUG
from qa_platform.storage import init_database, new_session

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
TTL = timedelta(minutes=30)


def _context():
    """Session plus (tenant, project) for the seeded default tenant."""
    init_database()
    session = new_session()
    tenant = session.scalar(select(Tenant).where(Tenant.slug == DEFAULT_TENANT_SLUG))
    project = session.scalar(
        select(Project).where(
            Project.tenant_id == tenant.id,  # type: ignore[union-attr]
            Project.key == DEFAULT_PROJECT_KEY,
        )
    )
    assert tenant is not None and project is not None
    return session, tenant, project


def _request(session, tenant, project, **overrides):
    params = {
        "tenant_id": tenant.id,
        "project_id": project.id,
        "workflow_run_id": "wf-1",
        "test_key": "orders.create.valid",
        "target_url": "http://127.0.0.1:9000",
        "environment": "test",
        "plan_hash": "abc123",
        "clock": lambda: NOW,
        "ttl": TTL,
    }
    params.update(overrides)
    return request_approval(session, **params)


def test_request_creates_a_pending_approval_with_bindings() -> None:
    session, tenant, project = _context()
    try:
        approval = _request(session, tenant, project)
        session.commit()
        assert approval.status == ApprovalStatus.PENDING
        assert approval.target_url == "http://127.0.0.1:9000"
        assert approval.environment == "test"
        assert approval.plan_hash == "abc123"
        assert approval.expires_at == NOW + TTL
        assert approval.decided_at is None and approval.decided_by is None
        # Requesting approval is itself audited.
        events = audit.list_events(
            session, tenant_id=tenant.id, action=audit.APPROVAL_REQUESTED
        )
        assert len(events) == 1
        assert events[0].entity_id == approval.id
    finally:
        session.close()


def test_request_approval_is_idempotent_per_workflow_and_test() -> None:
    session, tenant, project = _context()
    try:
        first = _request(session, tenant, project)
        second = _request(session, tenant, project)
        session.commit()
        assert first.id == second.id
        count = session.scalar(select(func.count()).select_from(Approval))
        assert count == 1
    finally:
        session.close()


def test_decision_requires_a_named_human_actor() -> None:
    session, tenant, project = _context()
    try:
        approval = _request(session, tenant, project)
        session.commit()
        with pytest.raises(CheckerError, match="named human actor"):
            decide_approval(
                session,
                approval_id=approval.id,
                tenant_id=tenant.id,
                approved=True,
                actor="   ",
                clock=lambda: NOW,
            )
        assert approval.status == ApprovalStatus.PENDING
    finally:
        session.close()


def test_approval_records_the_deciding_human() -> None:
    session, tenant, project = _context()
    try:
        approval = _request(session, tenant, project)
        session.commit()
        decided = decide_approval(
            session,
            approval_id=approval.id,
            tenant_id=tenant.id,
            approved=True,
            actor="alice",
            reason="reviewed the change",
            clock=lambda: NOW,
        )
        session.commit()
        assert decided.status == ApprovalStatus.APPROVED
        assert decided.decided_by == "alice"
        assert decided.decision_reason == "reviewed the change"
        assert decided.decided_at == NOW

        events = audit.list_events(session, tenant_id=tenant.id, action=audit.APPROVAL_DECIDED)
        assert len(events) == 1
        assert events[0].actor == "alice"
    finally:
        session.close()


def test_rejection_is_recorded_and_never_valid() -> None:
    session, tenant, project = _context()
    try:
        approval = _request(session, tenant, project)
        session.commit()
        decide_approval(
            session,
            approval_id=approval.id,
            tenant_id=tenant.id,
            approved=False,
            actor="bob",
            clock=lambda: NOW,
        )
        session.commit()
        assert approval.status == ApprovalStatus.REJECTED
        ok, reason = approval_is_valid(
            approval,
            target_url="http://127.0.0.1:9000",
            environment="test",
            plan_hash="abc123",
            clock=lambda: NOW,
        )
        assert ok is False and "rejected" in reason
    finally:
        session.close()


def test_deciding_twice_is_refused() -> None:
    session, tenant, project = _context()
    try:
        approval = _request(session, tenant, project)
        session.commit()
        decide_approval(
            session, approval_id=approval.id, tenant_id=tenant.id,
            approved=True, actor="alice", clock=lambda: NOW,
        )
        session.commit()
        with pytest.raises(CheckerError, match="already approved"):
            decide_approval(
                session, approval_id=approval.id, tenant_id=tenant.id,
                approved=False, actor="mallory", clock=lambda: NOW,
            )
        assert approval.decided_by == "alice"
    finally:
        session.close()


def test_deciding_after_expiry_fails_and_marks_expired() -> None:
    session, tenant, project = _context()
    try:
        approval = _request(session, tenant, project)
        session.commit()
        late = NOW + TTL + timedelta(seconds=1)
        with pytest.raises(CheckerError, match="expired"):
            decide_approval(
                session, approval_id=approval.id, tenant_id=tenant.id,
                approved=True, actor="alice", clock=lambda: late,
            )
        assert approval.status == ApprovalStatus.EXPIRED
        events = audit.list_events(session, tenant_id=tenant.id, action=audit.APPROVAL_EXPIRED)
        assert len(events) == 1
    finally:
        session.close()


def test_validity_requires_every_binding_to_still_match() -> None:
    session, tenant, project = _context()
    try:
        approval = _request(session, tenant, project)
        session.commit()
        decide_approval(
            session, approval_id=approval.id, tenant_id=tenant.id,
            approved=True, actor="alice", clock=lambda: NOW,
        )
        session.commit()

        bindings = {
            "target_url": "http://127.0.0.1:9000",
            "environment": "test",
            "plan_hash": "abc123",
        }

        # Baseline: approved, unexpired, all bindings match.
        ok, reason = approval_is_valid(approval, clock=lambda: NOW, **bindings)
        assert ok is True and reason == "approved"

        # Target changed since approval → invalid.
        ok, reason = approval_is_valid(
            approval, clock=lambda: NOW, **{**bindings, "target_url": "http://127.0.0.1:9999"}
        )
        assert ok is False and "target changed" in reason

        # Environment changed → invalid.
        ok, reason = approval_is_valid(
            approval, clock=lambda: NOW, **{**bindings, "environment": "staging"}
        )
        assert ok is False and "environment changed" in reason

        # Plan changed → invalid (G2: old approvals cannot bless new plans).
        ok, reason = approval_is_valid(
            approval, clock=lambda: NOW, **{**bindings, "plan_hash": "different"}
        )
        assert ok is False and "plan changed" in reason

        # Expired → invalid even though it was once approved.
        after = NOW + TTL + timedelta(seconds=1)
        ok, reason = approval_is_valid(approval, clock=lambda: after, **bindings)
        assert ok is False and "expired" in reason
    finally:
        session.close()


def test_pending_approval_is_not_yet_valid() -> None:
    session, tenant, project = _context()
    try:
        approval = _request(session, tenant, project)
        session.commit()
        ok, reason = approval_is_valid(
            approval,
            target_url="http://127.0.0.1:9000",
            environment="test",
            plan_hash="abc123",
            clock=lambda: NOW,
        )
        assert ok is False and "pending" in reason
    finally:
        session.close()


def test_other_tenants_can_neither_see_nor_decide_an_approval() -> None:
    session, tenant, project = _context()
    try:
        from qa_platform.db_models import Tenant as TenantModel
        from qa_platform.db_models import utcnow

        other = TenantModel(slug="intruder", name="Intruder", created_at=utcnow())
        session.add(other)
        session.flush()

        approval = _request(session, tenant, project)
        session.commit()

        assert (
            approvals.get_approval(session, approval_id=approval.id, tenant_id=other.id)
            is None
        )
        with pytest.raises(CheckerError, match="not found"):
            decide_approval(
                session, approval_id=approval.id, tenant_id=other.id,
                approved=True, actor="intruder", clock=lambda: NOW,
            )
        assert approval.status == ApprovalStatus.PENDING
    finally:
        session.close()


def test_expire_due_approvals_flips_stale_pending_rows() -> None:
    session, tenant, project = _context()
    try:
        approval = _request(session, tenant, project)
        session.commit()

        before = NOW + TTL - timedelta(seconds=1)
        assert approvals.expire_due_approvals(session, clock=lambda: before) == 0
        assert approval.status == ApprovalStatus.PENDING

        after = NOW + TTL
        assert approvals.expire_due_approvals(session, clock=lambda: after) == 1
        session.commit()
        assert approval.status == ApprovalStatus.EXPIRED
        events = audit.list_events(session, tenant_id=tenant.id, action=audit.APPROVAL_EXPIRED)
        assert len(events) == 1
    finally:
        session.close()
