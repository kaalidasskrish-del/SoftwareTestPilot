"""Append-only audit trail gates (acceptance G6, tenant scoping for G8)."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from qa_platform import audit
from qa_platform.db_models import AuditEvent, Tenant, utcnow
from qa_platform.settings import DEFAULT_TENANT_SLUG
from qa_platform.storage import init_database, new_session


def _session_with_tenants():
    """Fresh session over a migrated-then-created temp DB with two tenants."""
    init_database()
    session = new_session()
    tenant = session.scalar(select(Tenant).where(Tenant.slug == DEFAULT_TENANT_SLUG))
    assert tenant is not None
    other = Tenant(slug="other-tenant", name="Other tenant", created_at=utcnow())
    session.add(other)
    session.flush()
    return session, tenant, other


def test_recorded_events_are_readable_with_utf8_detail() -> None:
    session, tenant, _ = _session_with_tenants()
    try:
        row = audit.record_event(
            session,
            tenant_id=tenant.id,
            action=audit.RUN_STARTED,
            entity_type="run",
            entity_id="run-1",
            detail={"note": "précis — 证据"},
        )
        session.commit()

        events = audit.list_events(session, tenant_id=tenant.id)
        assert [e.id for e in events] == [row.id]
        assert events[0].detail_json == '{"note": "précis — 证据"}'
        assert events[0].actor == audit.ACTOR_SYSTEM
    finally:
        session.close()


def test_audit_events_cannot_be_updated() -> None:
    session, tenant, _ = _session_with_tenants()
    try:
        row = audit.record_event(
            session,
            tenant_id=tenant.id,
            action=audit.RUN_COMPLETED,
            entity_type="run",
            entity_id="run-1",
        )
        session.commit()

        row.actor = "tampered"
        with pytest.raises(ValueError, match="append-only"):
            session.commit()
        session.rollback()

        # The stored row still has the original values.
        stored = session.get(AuditEvent, row.id)
        assert stored is not None
        assert stored.actor == audit.ACTOR_SYSTEM
    finally:
        session.close()


def test_audit_events_cannot_be_deleted() -> None:
    session, tenant, _ = _session_with_tenants()
    try:
        row = audit.record_event(
            session,
            tenant_id=tenant.id,
            action=audit.RUN_FAILED,
            entity_type="run",
            entity_id="run-1",
        )
        session.commit()

        session.delete(row)
        with pytest.raises(ValueError, match="append-only"):
            session.commit()
        session.rollback()

        assert session.get(AuditEvent, row.id) is not None
    finally:
        session.close()


def test_audit_reads_never_cross_tenants() -> None:
    session, tenant, other = _session_with_tenants()
    try:
        mine = audit.record_event(
            session,
            tenant_id=tenant.id,
            action=audit.RUN_STARTED,
            entity_type="run",
            entity_id="run-a",
        )
        theirs = audit.record_event(
            session,
            tenant_id=other.id,
            action=audit.RUN_STARTED,
            entity_type="run",
            entity_id="run-b",
        )
        session.commit()

        assert [e.id for e in audit.list_events(session, tenant_id=tenant.id)] == [mine.id]
        assert [e.id for e in audit.list_events(session, tenant_id=other.id)] == [theirs.id]
        assert audit.list_events(session, tenant_id=tenant.id, entity_id="run-b") == []
    finally:
        session.close()
