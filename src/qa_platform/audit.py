"""Append-only audit trail for governance decisions.

Every meaningful action (run start/finish, approval request/decision,
policy block, test skip) is recorded as an immutable event. Rows are never
updated or deleted: that is enforced in ``db_models`` by SQLAlchemy
``before_update`` / ``before_delete`` listeners that raise, so neither a
buggy session nor a malicious one can rewrite history.

Reads are tenant-scoped: one tenant never sees another tenant's events.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db_models import AuditEvent

# Canonical action names — stable strings, queried and asserted by tests.
RUN_STARTED = "run.started"
RUN_COMPLETED = "run.completed"
RUN_FAILED = "run.failed"
POLICY_BLOCKED = "policy.blocked"
APPROVAL_REQUESTED = "approval.requested"
APPROVAL_DECIDED = "approval.decided"
APPROVAL_EXPIRED = "approval.expired"
TEST_EXECUTED = "test.executed"
TEST_SKIPPED = "test.skipped"

# Canonical actor names for non-human events. Human decisions use the
# person's own name, supplied via the API's X-Actor header (Step C).
ACTOR_SYSTEM = "system"
ACTOR_WORKER = "worker"


def record_event(
    session: Session,
    *,
    tenant_id: int,
    action: str,
    entity_type: str,
    entity_id: str,
    actor: str = ACTOR_SYSTEM,
    detail: dict[str, Any] | None = None,
) -> AuditEvent:
    """Append one immutable audit event inside the caller's transaction."""
    row = AuditEvent(
        tenant_id=tenant_id,
        actor=actor,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        detail_json=json.dumps(
            detail or {}, sort_keys=True, ensure_ascii=False, default=str
        ),
    )
    session.add(row)
    session.flush()
    return row


def list_events(
    session: Session,
    *,
    tenant_id: int,
    action: str | None = None,
    entity_id: str | None = None,
    limit: int = 200,
) -> list[AuditEvent]:
    """Read events for exactly one tenant — audit reads never cross tenants."""
    stmt = select(AuditEvent).where(AuditEvent.tenant_id == tenant_id)
    if action is not None:
        stmt = stmt.where(AuditEvent.action == action)
    if entity_id is not None:
        stmt = stmt.where(AuditEvent.entity_id == entity_id)
    stmt = stmt.order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc()).limit(limit)
    return list(session.scalars(stmt))
