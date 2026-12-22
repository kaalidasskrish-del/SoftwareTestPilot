"""Durable-run control API tests (Brick 2, Step C).

A fake Temporal client stands in for the real one, so these tests pin the HTTP
contract itself: 503 when no connection exists, a typed ``RunStartRequest``
when one does, local-only targets, named-human decisions, tenant-scoped
approval/audit reads, and cancel authorization via the audit trail.

No workflow executes here — workflow behaviour is covered by
``test_temporal_workflows`` and ``test_workflow_approvals_e2e``.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from temporalio.service import RPCError, RPCStatusCode

from qa_platform import approvals, audit
from qa_platform.control_api import create_app
from qa_platform.db_models import Approval, Project, Tenant
from qa_platform.models import EnvironmentKind
from qa_platform.storage import get_tenant, session_scope
from qa_platform.workflows.contracts import ApprovalSignal, RunStartRequest


class FakeHandle:
    def __init__(self, workflow_id: str, signal_error: Exception | None = None) -> None:
        self.workflow_id = workflow_id
        self.signals: list[tuple[str, Any]] = []
        self.signal_error = signal_error

    async def signal(self, name: str, arg: Any = None) -> None:
        if self.signal_error is not None:
            raise self.signal_error
        self.signals.append((name, arg))


class FakeTemporal:
    """Records starts and signals; can be told to fail signals per workflow."""

    def __init__(self) -> None:
        self.started: list[tuple[str, Any, str]] = []
        self.handles: dict[str, FakeHandle] = {}
        self.signal_errors: dict[str, Exception] = {}

    async def start_workflow(
        self, workflow: Any, arg: Any, *, id: str, task_queue: str, **kwargs: Any
    ) -> FakeHandle:
        self.started.append((id, arg, task_queue))
        return self.handles.setdefault(id, FakeHandle(id))

    def get_workflow_handle(self, workflow_id: str, **kwargs: Any) -> FakeHandle:
        handle = self.handles.get(workflow_id)
        if handle is None:
            handle = FakeHandle(
                workflow_id, signal_error=self.signal_errors.get(workflow_id)
            )
            self.handles[workflow_id] = handle
        return handle


@pytest.fixture()
def fake() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture()
def client(isolated_data_dir: Path, fake: FakeTemporal) -> Iterator[TestClient]:
    with TestClient(create_app(temporal_client=fake)) as test_client:
        yield test_client


def _seed_approval(
    *,
    workflow_run_id: str = "wf-1",
    ttl: timedelta = timedelta(minutes=30),
) -> str:
    with session_scope() as session:
        tenant = get_tenant(session, "default")
        assert tenant is not None
        project = session.scalar(
            select(Project).where(
                Project.tenant_id == tenant.id, Project.key == "sample-orders"
            )
        )
        assert project is not None
        approval = approvals.request_approval(
            session,
            tenant_id=tenant.id,
            project_id=project.id,
            workflow_run_id=workflow_run_id,
            test_key="orders.create.valid",
            target_url="http://127.0.0.1:9000",
            environment="test",
            plan_hash="a" * 64,
            requested_by="worker",
            ttl=ttl,
        )
        return approval.id


def _seed_run_started(workflow_id: str) -> None:
    with session_scope() as session:
        tenant = get_tenant(session, "default")
        assert tenant is not None
        audit.record_event(
            session,
            tenant_id=tenant.id,
            action=audit.RUN_STARTED,
            entity_type="workflow_run",
            entity_id=workflow_id,
            actor="pytest",
        )


def _approval_row(approval_id: str) -> Approval:
    with session_scope() as session:
        row = session.scalar(select(Approval).where(Approval.id == approval_id))
        assert row is not None
        return row


def test_durable_endpoints_answer_503_without_a_temporal_connection() -> None:
    with TestClient(create_app()) as plain:
        started = plain.post(
            "/api/projects/sample-orders/durable-runs",
            json={"base_url": "http://127.0.0.1:9000"},
        )
        cancelled = plain.post("/api/workflows/wf-1/cancel")
        approvals_list = plain.get("/api/approvals")

    assert started.status_code == 503
    assert "Temporal" in started.json()["detail"]
    assert cancelled.status_code == 503
    # Reads that need no workflow keep working without a connection.
    assert approvals_list.status_code == 200


def test_durable_run_starts_a_typed_workflow(
    client: TestClient, fake: FakeTemporal
) -> None:
    response = client.post(
        "/api/projects/sample-orders/durable-runs",
        json={"base_url": "http://127.0.0.1:9000", "environment": "staging"},
        headers={"X-Actor": "dave"},
    )
    assert response.status_code == 202
    payload = response.json()
    assert payload["run_id"] == payload["workflow_id"]
    assert payload["status"] == "started"
    assert payload["task_queue"] == "qa-platform"
    assert payload["environment"] == "staging"

    assert len(fake.started) == 1
    workflow_id, request, task_queue = fake.started[0]
    assert workflow_id == payload["run_id"]
    assert task_queue == "qa-platform"
    assert isinstance(request, RunStartRequest)
    assert request.workflow_run_id == payload["run_id"]
    assert request.tenant_slug == "default"
    assert request.project_key == "sample-orders"
    assert request.base_url == "http://127.0.0.1:9000"
    assert request.environment == EnvironmentKind.STAGING
    assert request.started_by == "dave"


def test_durable_run_body_rejects_unknown_fields(
    client: TestClient, fake: FakeTemporal
) -> None:
    response = client.post(
        "/api/projects/sample-orders/durable-runs",
        json={"base_url": "http://127.0.0.1:9000", "bogus": 1},
    )
    assert response.status_code == 422
    assert fake.started == []


def test_durable_run_rejects_non_local_targets(
    client: TestClient, fake: FakeTemporal
) -> None:
    response = client.post(
        "/api/projects/sample-orders/durable-runs",
        json={"base_url": "https://api.example.com"},
    )
    assert response.status_code == 400
    assert "localhost" in response.json()["detail"]
    assert fake.started == [], "nothing may start for a non-local target"


def test_durable_run_requires_an_existing_project(
    client: TestClient, fake: FakeTemporal
) -> None:
    response = client.post(
        "/api/projects/no-such-project/durable-runs",
        json={"base_url": "http://127.0.0.1:9000"},
    )
    assert response.status_code == 404
    assert fake.started == []


def test_decision_requires_a_named_actor(client: TestClient) -> None:
    approval_id = _seed_approval()

    response = client.post(
        f"/api/approvals/{approval_id}/decision", json={"approved": True}
    )

    assert response.status_code == 400
    assert "X-Actor" in response.json()["detail"]
    assert _approval_row(approval_id).status == approvals.ApprovalStatus.PENDING


def test_decision_records_the_human_and_wakes_the_workflow(
    client: TestClient, fake: FakeTemporal
) -> None:
    approval_id = _seed_approval(workflow_run_id="wf-signal")

    response = client.post(
        f"/api/approvals/{approval_id}/decision",
        json={"approved": True, "reason": "looks good"},
        headers={"X-Actor": "alice"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "approved"
    assert payload["decided_by"] == "alice"
    assert payload["decision_reason"] == "looks good"

    handle = fake.handles["wf-signal"]
    assert len(handle.signals) == 1
    name, signal = handle.signals[0]
    assert name == "approval_decision"
    assert isinstance(signal, ApprovalSignal)
    assert signal.approval_id == approval_id
    assert signal.approved is True
    assert signal.actor == "alice"

    with session_scope() as session:
        tenant = get_tenant(session, "default")
        assert tenant is not None
        events = audit.list_events(
            session, tenant_id=tenant.id, action=audit.APPROVAL_DECIDED
        )
        assert [event.actor for event in events] == ["alice"]


def test_deciding_twice_is_refused_and_signals_once(
    client: TestClient, fake: FakeTemporal
) -> None:
    approval_id = _seed_approval(workflow_run_id="wf-once")

    first = client.post(
        f"/api/approvals/{approval_id}/decision",
        json={"approved": True},
        headers={"X-Actor": "alice"},
    )
    second = client.post(
        f"/api/approvals/{approval_id}/decision",
        json={"approved": False},
        headers={"X-Actor": "mallory"},
    )

    assert first.status_code == 200
    assert second.status_code == 400
    assert "already approved" in second.json()["detail"]
    assert _approval_row(approval_id).decided_by == "alice"
    assert len(fake.handles["wf-once"].signals) == 1


def test_decision_after_expiry_marks_the_row_and_still_fails(
    client: TestClient, fake: FakeTemporal
) -> None:
    approval_id = _seed_approval(workflow_run_id="wf-late", ttl=timedelta(seconds=-10))

    response = client.post(
        f"/api/approvals/{approval_id}/decision",
        json={"approved": True},
        headers={"X-Actor": "alice"},
    )

    assert response.status_code == 400
    assert "expired" in response.json()["detail"].lower()
    assert _approval_row(approval_id).status == approvals.ApprovalStatus.EXPIRED
    # The refusal history is committed even though the request failed.
    with session_scope() as session:
        tenant = get_tenant(session, "default")
        assert tenant is not None
        events = audit.list_events(
            session, tenant_id=tenant.id, action=audit.APPROVAL_EXPIRED
        )
        assert len(events) == 1
    # No wake-up signal: the workflow must re-read the expired row itself.
    assert fake.handles.get("wf-late") is None or fake.handles["wf-late"].signals == []


def test_decision_on_unknown_approval_is_400(client: TestClient) -> None:
    response = client.post(
        "/api/approvals/no-such-approval/decision",
        json={"approved": True},
        headers={"X-Actor": "alice"},
    )
    assert response.status_code == 400
    assert "not found" in response.json()["detail"].lower()


def test_approvals_list_is_filtered_and_tenant_scoped(
    client: TestClient, isolated_data_dir: Path
) -> None:
    _seed_approval(workflow_run_id="wf-pending")
    approved_id = _seed_approval(workflow_run_id="wf-approved")
    client.post(
        f"/api/approvals/{approved_id}/decision",
        json={"approved": True},
        headers={"X-Actor": "alice"},
    )
    with session_scope() as session:
        session.add(Tenant(slug="acme", name="Acme Corp"))

    everything = client.get("/api/approvals").json()
    pending = client.get("/api/approvals", params={"status": "pending"}).json()
    other_tenant = client.get(
        "/api/approvals", headers={"X-Tenant": "acme"}
    ).json()

    assert len(everything) == 2
    assert [row["status"] for row in pending] == ["pending"]
    assert pending[0]["id"] != approved_id
    assert other_tenant == [], "approvals must never cross tenants"


def test_audit_events_are_filtered_and_tenant_scoped(
    client: TestClient, isolated_data_dir: Path
) -> None:
    _seed_run_started("wf-audit-1")
    _seed_run_started("wf-audit-2")
    with session_scope() as session:
        session.add(Tenant(slug="acme", name="Acme Corp"))

    filtered = client.get(
        "/api/audit-events", params={"action": audit.RUN_STARTED, "entity_id": "wf-audit-1"}
    ).json()
    limited = client.get("/api/audit-events", params={"limit": 1}).json()
    other_tenant = client.get(
        "/api/audit-events", headers={"X-Tenant": "acme"}
    ).json()

    assert len(filtered) == 1
    assert filtered[0]["entity_id"] == "wf-audit-1"
    assert filtered[0]["actor"] == "pytest"
    assert len(limited) == 1
    assert other_tenant == [], "audit reads must never cross tenants"


def test_cancel_requires_tenant_proof_before_signalling(
    client: TestClient, fake: FakeTemporal
) -> None:
    response = client.post("/api/workflows/never-started/cancel")

    assert response.status_code == 404
    assert fake.handles == {}, "no signal may be sent without audit proof"


def test_cancel_signals_the_proven_workflow(
    client: TestClient, fake: FakeTemporal
) -> None:
    _seed_run_started("wf-cancel")

    response = client.post("/api/workflows/wf-cancel/cancel")

    assert response.status_code == 202
    assert response.json() == {"workflow_id": "wf-cancel", "status": "cancelling"}
    assert fake.handles["wf-cancel"].signals == [("cancel", None)]


def test_cancel_maps_a_missing_workflow_to_404(
    client: TestClient, fake: FakeTemporal
) -> None:
    _seed_run_started("wf-gone")
    fake.signal_errors["wf-gone"] = RPCError(
        "no such workflow", RPCStatusCode.NOT_FOUND, b""
    )

    response = client.post("/api/workflows/wf-gone/cancel")

    assert response.status_code == 404
    assert "wf-gone" in response.json()["detail"]


def test_cancel_maps_other_rpc_errors_to_502(
    client: TestClient, fake: FakeTemporal
) -> None:
    _seed_run_started("wf-unavailable")
    fake.signal_errors["wf-unavailable"] = RPCError(
        "front end down", RPCStatusCode.UNAVAILABLE, b""
    )

    response = client.post("/api/workflows/wf-unavailable/cancel")

    assert response.status_code == 502
    assert "cancel" in response.json()["detail"].lower()
