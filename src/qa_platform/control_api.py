"""Control plane API (Bricks 1 + 2).

Serves the same deterministic reports the CLI writes, backed by the database,
so a run survives restarts and is available to the UI. Tenancy is resolved
per request and every lookup is scoped to the caller's tenant.

Brick 2 adds durable runs, approval decisions, the audit trail and workflow
cancellation. Those endpoints need a Temporal connection: when none is
configured they answer 503 and everything else keeps working.
"""

from __future__ import annotations

import json
import mimetypes
import re
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, cast

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.datastructures import MutableHeaders
from starlette.middleware.base import RequestResponseEndpoint
from temporalio.client import Client
from temporalio.service import RPCError, RPCStatusCode

from . import __version__, approvals, audit, temporal_service
from .db_models import (
    Approval,
    Environment,
    Project,
    Requirement,
    RequirementTestLink,
    Run,
    RunResult,
    Tenant,
    TestCaseRow,
)
from .errors import CheckerError
from .evidence_store import EvidenceStore
from .models import RunReport
from .persistence import latest_outcome_for_test, persist_run, report_json_text
from .reporting import render_markdown
from .security import ensure_local_base_url
from .service import run_check
from .settings import (
    DEFAULT_TENANT_SLUG,
    api_key,
    auth_mode,
    data_dir,
    database_url,
    temporal_task_queue,
)
from .storage import get_tenant, init_database, new_session
from .workflows.contracts import ApprovalSignal, DecisionBody, RunStartRequest, StartRunBody
from .workflows.run_check import RunCheckWorkflow

_KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_UI_INDEX = Path(__file__).resolve().parents[2] / "ui" / "dist" / "index.html"


def get_db() -> Iterator[Session]:
    session = new_session()
    try:
        yield session
    finally:
        session.close()


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """Authorization foundation: optional shared key, off in local dev mode."""
    expected = api_key()
    if expected is None:
        return
    if x_api_key != expected:
        raise HTTPException(status_code=401, detail="Missing or invalid X-API-Key header.")


def _tenant(session: Session, x_tenant: str | None) -> Tenant:
    slug = (x_tenant or DEFAULT_TENANT_SLUG).strip()
    tenant = get_tenant(session, slug)
    if tenant is None:
        raise HTTPException(status_code=404, detail=f"Unknown tenant: {slug}")
    return tenant


def _project(session: Session, tenant: Tenant, project_key: str) -> Project:
    project = session.scalar(
        select(Project).where(Project.tenant_id == tenant.id, Project.key == project_key)
    )
    if project is None:
        raise HTTPException(status_code=404, detail=f"Unknown project: {project_key}")
    return project


def _run(session: Session, tenant: Tenant, run_id: str) -> Run:
    run = session.scalar(
        select(Run)
        .join(Project, Run.project_id == Project.id)
        .where(Project.tenant_id == tenant.id, Run.id == run_id)
    )
    if run is None:
        raise HTTPException(status_code=404, detail=f"Unknown run: {run_id}")
    return run


def _validate_key(value: str, label: str) -> str:
    key = value.strip()
    if not _KEY_PATTERN.match(key):
        raise HTTPException(
            status_code=422,
            detail=f"{label} must match {_KEY_PATTERN.pattern}",
        )
    return key


def _report_of(run: Run) -> RunReport:
    try:
        return RunReport.model_validate_json(run.report_json)
    except Exception as exc:  # pragma: no cover - stored reports are written by us
        raise HTTPException(
            status_code=500,
            detail=f"Stored report for run {run.id} is unreadable: {exc}",
        ) from exc


def create_app(
    temporal_client: Client | None = None,
    *,
    connect_temporal: bool = False,
) -> FastAPI:
    """Build the control plane.

    Args:
        temporal_client: an already-connected client. Tests inject a fake or a
            test-server client here; without one the durable endpoints answer
            503 and everything else works as usual.
        connect_temporal: connect to Temporal inside the lifespan, i.e. on the
            event loop uvicorn runs (used by ``serve()``). An unreachable front
            end degrades to 503 instead of failing startup.
    """
    init_database()

    # Windows registers .js as text/plain in the MIME registry, which browsers
    # reject for module scripts. Register the correct types explicitly.
    mimetypes.add_type("application/javascript", ".js")
    mimetypes.add_type("text/css", ".css")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        client = temporal_client
        if connect_temporal and client is None:
            client = await temporal_service.connect()
        app.state.temporal_client = client
        try:
            yield
        finally:
            app.state.temporal_client = None

    app = FastAPI(
        title="QA Platform control plane",
        version=__version__,
        description="Governed, evidence-first QA automation platform (Brick 1).",
        dependencies=[Depends(require_api_key)],
        lifespan=lifespan,
    )
    # Also set at construction so endpoints behave correctly when the app is
    # used without running its lifespan (plain TestClient usage in tests).
    app.state.temporal_client = temporal_client

    @app.middleware("http")
    async def _fresh_ui(request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Serve UI assets fresh: no stale bundle after a rebuild.

        Conditional headers are dropped so a browser can never keep a response
        whose body was cached under the wrong content type.
        """
        if not request.url.path.startswith("/api"):
            scope_headers = MutableHeaders(scope=request.scope)
            del scope_headers["if-none-match"]
            del scope_headers["if-modified-since"]
        response = await call_next(request)
        if not request.url.path.startswith("/api"):
            response.headers["cache-control"] = "no-cache"
        return response

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        scheme = database_url().split(":", 1)[0]
        return {
            "status": "ok",
            "version": __version__,
            "auth_mode": auth_mode(),
            "database": scheme,
        }

    @app.get("/api/projects")
    def list_projects(
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> list[dict[str, Any]]:
        tenant = _tenant(db, x_tenant)
        projects = db.scalars(
            select(Project).where(Project.tenant_id == tenant.id).order_by(Project.key)
        ).all()
        return [_project_dict(db, project) for project in projects]

    @app.post("/api/projects", status_code=201)
    def create_project(
        payload: dict[str, Any],
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> dict[str, Any]:
        tenant = _tenant(db, x_tenant)
        key = _validate_key(str(payload.get("key", "")), "project key")
        name = str(payload.get("name", "")).strip() or key
        existing = db.scalar(
            select(Project).where(Project.tenant_id == tenant.id, Project.key == key)
        )
        if existing is not None:
            raise HTTPException(status_code=409, detail=f"Project already exists: {key}")
        project = Project(
            tenant_id=tenant.id,
            key=key,
            name=name,
            description=str(payload.get("description", "")),
        )
        db.add(project)
        db.commit()
        db.refresh(project)
        return _project_dict(db, project)

    @app.get("/api/projects/{project_key}")
    def get_project(
        project_key: str,
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> dict[str, Any]:
        tenant = _tenant(db, x_tenant)
        return _project_dict(db, _project(db, tenant, project_key))

    @app.post("/api/projects/{project_key}/environments", status_code=201)
    def create_environment(
        project_key: str,
        payload: dict[str, Any],
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> dict[str, Any]:
        tenant = _tenant(db, x_tenant)
        project = _project(db, tenant, project_key)
        kind = str(payload.get("kind", "")).strip()
        base_url = str(payload.get("base_url", "")).strip()
        if not kind or not base_url:
            raise HTTPException(status_code=422, detail="kind and base_url are required.")
        environment = Environment(project_id=project.id, kind=kind, base_url=base_url)
        db.add(environment)
        db.commit()
        db.refresh(environment)
        return {
            "id": environment.id,
            "kind": environment.kind,
            "base_url": environment.base_url,
        }

    @app.get("/api/projects/{project_key}/runs")
    def list_runs(
        project_key: str,
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> list[dict[str, Any]]:
        tenant = _tenant(db, x_tenant)
        project = _project(db, tenant, project_key)
        runs = db.scalars(
            select(Run).where(Run.project_id == project.id).order_by(Run.started_at.desc())
        ).all()
        return [_run_summary(run) for run in runs]

    @app.post("/api/projects/{project_key}/runs", status_code=201)
    def create_run(
        project_key: str,
        body: dict[str, Any],
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> dict[str, Any]:
        tenant = _tenant(db, x_tenant)
        project = _project(db, tenant, project_key)
        base_url = str(body.get("base_url", "")).strip()
        if not base_url:
            raise HTTPException(status_code=422, detail="base_url is required.")
        try:
            report = run_check(base_url, output_dir=_scratch_dir(project.key))
        except CheckerError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        run = persist_run(db, project, report, kind="api")
        db.commit()
        response_payload: dict[str, Any] = json.loads(report_json_text(report))
        response_payload["run_id"] = run.id
        return response_payload

    @app.get("/api/runs/{run_id}")
    def get_run(
        run_id: str,
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> dict[str, Any]:
        tenant = _tenant(db, x_tenant)
        run = _run(db, tenant, run_id)
        payload: dict[str, Any] = json.loads(run.report_json)
        payload["run_id"] = run.id
        payload["project_key"] = _project_key(db, run)
        return payload

    @app.get("/api/runs/{run_id}/report.json")
    def get_run_report_json(
        run_id: str,
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> PlainTextResponse:
        tenant = _tenant(db, x_tenant)
        run = _run(db, tenant, run_id)
        return PlainTextResponse(
            run.report_json,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="report-{run.id}.json"'},
        )

    @app.get("/api/runs/{run_id}/report.md")
    def get_run_report_markdown(
        run_id: str,
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> PlainTextResponse:
        tenant = _tenant(db, x_tenant)
        run = _run(db, tenant, run_id)
        return PlainTextResponse(render_markdown(_report_of(run)), media_type="text/markdown")

    @app.get("/api/runs/{run_id}/results/{test_key}/evidence")
    def get_evidence(
        run_id: str,
        test_key: str,
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> dict[str, Any]:
        tenant = _tenant(db, x_tenant)
        run = _run(db, tenant, run_id)
        result = db.scalar(
            select(RunResult).where(RunResult.run_id == run.id, RunResult.test_key == test_key)
        )
        if result is None:
            raise HTTPException(
                status_code=404, detail=f"Unknown test {test_key} in run {run_id}"
            )
        store = EvidenceStore()
        payload: dict[str, Any] | None = None
        if result.evidence_path:
            payload = store.read_path(result.evidence_path)
        if payload is None:
            report = _report_of(run)
            match = next((r for r in report.results if r.test_id == test_key), None)
            if match is not None and match.evidence is not None:
                payload = match.evidence.model_dump(mode="json")
        if payload is None:
            raise HTTPException(status_code=404, detail="No evidence stored for this result.")
        return {
            "run_id": run.id,
            "test_key": test_key,
            "outcome": result.outcome,
            "evidence": payload,
        }

    @app.get("/api/projects/{project_key}/tests")
    def list_tests(
        project_key: str,
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> list[dict[str, Any]]:
        tenant = _tenant(db, x_tenant)
        project = _project(db, tenant, project_key)
        rows = db.scalars(
            select(TestCaseRow)
            .where(TestCaseRow.project_id == project.id)
            .order_by(TestCaseRow.test_key)
        ).all()
        return [
            {
                "id": row.id,
                "test_key": row.test_key,
                "name": row.name,
                "operation": row.operation,
                "check": row.check,
                "risk": row.risk,
            }
            for row in rows
        ]

    @app.get("/api/projects/{project_key}/requirements")
    def list_requirements(
        project_key: str,
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> list[dict[str, Any]]:
        tenant = _tenant(db, x_tenant)
        project = _project(db, tenant, project_key)
        requirements = db.scalars(
            select(Requirement)
            .where(Requirement.project_id == project.id)
            .order_by(Requirement.key)
        ).all()
        return [_requirement_dict(db, requirement) for requirement in requirements]

    @app.post("/api/projects/{project_key}/requirements", status_code=201)
    def create_requirement(
        project_key: str,
        payload: dict[str, Any],
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> dict[str, Any]:
        tenant = _tenant(db, x_tenant)
        project = _project(db, tenant, project_key)
        key = _validate_key(str(payload.get("key", "")), "requirement key")
        text = str(payload.get("text", "")).strip()
        if not text:
            raise HTTPException(status_code=422, detail="text is required.")
        existing = db.scalar(
            select(Requirement).where(
                Requirement.project_id == project.id, Requirement.key == key
            )
        )
        if existing is not None:
            raise HTTPException(status_code=409, detail=f"Requirement already exists: {key}")
        requirement = Requirement(
            project_id=project.id,
            key=key,
            text=text,
            source=str(payload.get("source", "")),
        )
        db.add(requirement)
        db.commit()
        db.refresh(requirement)
        return _requirement_dict(db, requirement)

    @app.post(
        "/api/projects/{project_key}/requirements/{requirement_key}/tests", status_code=201
    )
    def link_requirement_test(
        project_key: str,
        requirement_key: str,
        payload: dict[str, Any],
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> dict[str, Any]:
        tenant = _tenant(db, x_tenant)
        project = _project(db, tenant, project_key)
        requirement = db.scalar(
            select(Requirement).where(
                Requirement.project_id == project.id, Requirement.key == requirement_key
            )
        )
        if requirement is None:
            raise HTTPException(status_code=404, detail=f"Unknown requirement: {requirement_key}")
        test_key = str(payload.get("test_key", "")).strip()
        test_case = db.scalar(
            select(TestCaseRow).where(
                TestCaseRow.project_id == project.id, TestCaseRow.test_key == test_key
            )
        )
        if test_case is None:
            raise HTTPException(status_code=404, detail=f"Unknown test: {test_key}")
        existing = db.scalar(
            select(RequirementTestLink).where(
                RequirementTestLink.requirement_id == requirement.id,
                RequirementTestLink.test_case_id == test_case.id,
            )
        )
        if existing is None:
            db.add(
                RequirementTestLink(requirement_id=requirement.id, test_case_id=test_case.id)
            )
            db.commit()
        return _requirement_dict(db, requirement)

    @app.get("/api/projects/{project_key}/traceability")
    def traceability(
        project_key: str,
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> dict[str, Any]:
        tenant = _tenant(db, x_tenant)
        project = _project(db, tenant, project_key)
        requirements = db.scalars(
            select(Requirement)
            .where(Requirement.project_id == project.id)
            .order_by(Requirement.key)
        ).all()
        tests = db.scalars(
            select(TestCaseRow).where(TestCaseRow.project_id == project.id)
        ).all()
        linked_ids = {
            link.test_case_id
            for requirement in requirements
            for link in requirement.links
        }
        run_count = db.scalar(
            select(func.count()).select_from(Run).where(Run.project_id == project.id)
        )
        return {
            "project_key": project.key,
            "run_count": int(run_count or 0),
            "requirements": [
                {
                    "key": requirement.key,
                    "text": requirement.text,
                    "source": requirement.source,
                    "tests": [
                        {
                            "test_key": link.test_case.test_key,
                            "name": link.test_case.name,
                            "check": link.test_case.check,
                            "latest_outcome": _latest_outcome(
                                db, project.id, link.test_case.test_key
                            ),
                        }
                        for link in requirement.links
                    ],
                }
                for requirement in requirements
            ],
            "unlinked_tests": [
                {"test_key": row.test_key, "name": row.name, "check": row.check}
                for row in tests
                if row.id not in linked_ids
            ],
        }

    # ------------------------------------------------------------------
    # Brick 2: durable runs, approvals, audit trail, cancellation.
    # ------------------------------------------------------------------

    @app.post("/api/projects/{project_key}/durable-runs", status_code=202)
    async def start_durable_run(
        project_key: str,
        body: StartRunBody,
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
        x_actor: str | None = Header(default=None),
    ) -> dict[str, Any]:
        client = _temporal(app)
        tenant = _tenant(db, x_tenant)
        project = _project(db, tenant, project_key)
        try:
            base_url = ensure_local_base_url(body.base_url)
        except CheckerError as exc:
            # Same status as Brick 1's synchronous run endpoint: a non-local
            # target is rejected before anything is started.
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        # The API issues the run id; it doubles as the workflow id, so audit
        # events, approvals and cancel all refer to the same identifier.
        run_id = str(uuid.uuid4())
        request = RunStartRequest(
            workflow_run_id=run_id,
            tenant_slug=tenant.slug,
            project_key=project.key,
            base_url=base_url,
            environment=body.environment,
            kind=body.kind,
            approval_ttl_seconds=body.approval_ttl_seconds,
            started_by=(x_actor or "").strip() or "api",
        )
        queue = temporal_task_queue()
        await client.start_workflow(RunCheckWorkflow.run, request, id=run_id, task_queue=queue)
        return {
            "run_id": run_id,
            "workflow_id": run_id,
            "status": "started",
            "task_queue": queue,
            "environment": str(request.environment),
        }

    @app.get("/api/approvals")
    def list_approvals(
        status: str | None = Query(default=None),
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> list[dict[str, Any]]:
        tenant = _tenant(db, x_tenant)
        stmt = select(Approval).where(Approval.tenant_id == tenant.id)
        wanted = (status or "").strip()
        if wanted:
            stmt = stmt.where(Approval.status == wanted)
        stmt = stmt.order_by(Approval.requested_at.desc(), Approval.id)
        return [_approval_dict(row) for row in db.scalars(stmt).all()]

    @app.post("/api/approvals/{approval_id}/decision")
    async def record_approval_decision(
        approval_id: str,
        body: DecisionBody,
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
        x_actor: str | None = Header(default=None),
    ) -> dict[str, Any]:
        tenant = _tenant(db, x_tenant)
        actor = (x_actor or "").strip()
        if not actor:
            raise HTTPException(
                status_code=400,
                detail=(
                    "X-Actor header with the approver's name is required; "
                    "approvals are decided by named humans only."
                ),
            )
        try:
            approval = approvals.decide_approval(
                db,
                approval_id=approval_id,
                tenant_id=tenant.id,
                approved=body.approved,
                actor=actor,
                reason=body.reason,
            )
        except CheckerError as exc:
            # Commit anyway: the expiry path marks the row and audits it
            # before raising, and that history must survive the refusal.
            db.commit()
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        db.commit()

        # Best-effort wake-up. The workflow re-reads the database either way,
        # so a lost signal delays the run but can never change the verdict.
        client = getattr(app.state, "temporal_client", None)
        if client is not None:
            try:
                await client.get_workflow_handle(approval.workflow_run_id).signal(
                    "approval_decision",
                    ApprovalSignal(
                        approval_id=approval.id,
                        approved=body.approved,
                        actor=actor,
                        reason=body.reason,
                    ),
                )
            except Exception:  # workflow already finished, or front end down
                pass
        return _approval_dict(approval)

    @app.get("/api/audit-events")
    def list_audit_events(
        action: str | None = Query(default=None),
        entity_id: str | None = Query(default=None),
        limit: int = Query(default=200, ge=1, le=1000),
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> list[dict[str, Any]]:
        tenant = _tenant(db, x_tenant)
        events = audit.list_events(
            db, tenant_id=tenant.id, action=action, entity_id=entity_id, limit=limit
        )
        return [
            {
                "id": event.id,
                "occurred_at": event.occurred_at.isoformat() if event.occurred_at else None,
                "actor": event.actor,
                "action": event.action,
                "entity_type": event.entity_type,
                "entity_id": event.entity_id,
                "detail": json.loads(event.detail_json or "{}"),
            }
            for event in events
        ]

    @app.post("/api/workflows/{workflow_id}/cancel", status_code=202)
    async def cancel_workflow(
        workflow_id: str,
        db: Session = Depends(get_db),
        x_tenant: str | None = Header(default=None),
    ) -> dict[str, Any]:
        client = _temporal(app)
        tenant = _tenant(db, x_tenant)
        # Tenant proof: only the tenant whose run.started event names this
        # workflow may cancel it — the audit trail is the authorization.
        started = audit.list_events(
            db,
            tenant_id=tenant.id,
            action=audit.RUN_STARTED,
            entity_id=workflow_id,
            limit=1,
        )
        if not started:
            raise HTTPException(status_code=404, detail=f"Unknown workflow: {workflow_id}")
        try:
            await client.get_workflow_handle(workflow_id).signal("cancel")
        except RPCError as exc:
            if exc.status == RPCStatusCode.NOT_FOUND:
                raise HTTPException(
                    status_code=404, detail=f"Unknown workflow: {workflow_id}"
                ) from exc
            raise HTTPException(
                status_code=502,
                detail=f"Could not deliver the cancel signal: {exc.message}",
            ) from exc
        return {"workflow_id": workflow_id, "status": "cancelling"}

    if _UI_INDEX.is_file():
        app.mount("/", StaticFiles(directory=str(_UI_INDEX.parent), html=True), name="ui")

    return app


def _temporal(app: FastAPI) -> Client:
    """The connected Temporal client, or 503 when durable runs are unavailable."""
    client = cast(Client | None, getattr(app.state, "temporal_client", None))
    if client is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "Temporal is not connected; durable runs are unavailable. "
                "Start a dev server (temporal server start-dev) and run "
                "'qa_platform worker'."
            ),
        )
    return client


def _approval_dict(approval: Approval) -> dict[str, Any]:
    return {
        "id": approval.id,
        "workflow_run_id": approval.workflow_run_id,
        "test_key": approval.test_key,
        "target_url": approval.target_url,
        "environment": approval.environment,
        "plan_hash": approval.plan_hash,
        "status": approval.status,
        "requested_at": approval.requested_at.isoformat() if approval.requested_at else None,
        "expires_at": approval.expires_at.isoformat() if approval.expires_at else None,
        "requested_by": approval.requested_by,
        "decided_at": approval.decided_at.isoformat() if approval.decided_at else None,
        "decided_by": approval.decided_by,
        "decision_reason": approval.decision_reason,
    }


def _scratch_dir(project_key: str) -> Path:
    path = data_dir() / "runs" / project_key
    path.mkdir(parents=True, exist_ok=True)
    return path


def _project_key(db: Session, run: Run) -> str:
    project = db.scalar(select(Project).where(Project.id == run.project_id))
    return project.key if project else ""


def _project_dict(db: Session, project: Project) -> dict[str, Any]:
    environments = db.scalars(
        select(Environment).where(Environment.project_id == project.id).order_by(Environment.kind)
    ).all()
    run_count = db.scalar(
        select(func.count()).select_from(Run).where(Run.project_id == project.id)
    )
    return {
        "id": project.id,
        "key": project.key,
        "name": project.name,
        "description": project.description,
        "environments": [
            {"id": env.id, "kind": env.kind, "base_url": env.base_url} for env in environments
        ],
        "run_count": int(run_count or 0),
    }


def _run_summary(run: Run) -> dict[str, Any]:
    return {
        "run_id": run.id,
        "kind": run.kind,
        "status": run.status,
        "base_url": run.base_url,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "spec_title": run.spec_title,
        "spec_sha256": run.spec_sha256,
        "plan_hash": run.plan_hash,
        "tool_version": run.tool_version,
        "summary": {
            "total": run.summary_total,
            "passed": run.summary_passed,
            "failed": run.summary_failed,
            "not_run": run.summary_not_run,
        },
    }


def _requirement_dict(db: Session, requirement: Requirement) -> dict[str, Any]:
    return {
        "id": requirement.id,
        "key": requirement.key,
        "text": requirement.text,
        "source": requirement.source,
        "test_keys": [link.test_case.test_key for link in requirement.links],
    }


def _latest_outcome(db: Session, project_id: int, test_key: str) -> str | None:
    return latest_outcome_for_test(db, project_id, test_key)


def serve(host: str = "127.0.0.1", port: int = 8000) -> None:  # pragma: no cover - dev server
    import uvicorn

    # connect_temporal: connect inside the lifespan (uvicorn's event loop). An
    # unreachable Temporal front end degrades the durable endpoints to 503
    # instead of refusing to start — Brick 0/1 never depend on Temporal.
    uvicorn.run(create_app(connect_temporal=True), host=host, port=port, log_level="info")
