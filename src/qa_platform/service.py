from __future__ import annotations

import asyncio
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import uvicorn
from sqlalchemy import select

from .db_models import Project
from .demo_orders_api import create_app
from .discovery import discover_samples
from .errors import CheckerError
from .models import RunReport, TestPlan
from .persistence import persist_run
from .planner import plan_spec
from .reporting import build_report, write_report
from .runner import execute_plan
from .security import ensure_local_base_url
from .settings import DEFAULT_PROJECT_KEY, DEFAULT_TENANT_SLUG
from .spec import SpecDocument, SpecError
from .storage import get_tenant, init_database, session_scope

_REQUEST_TIMEOUT_SECONDS = 5.0
_STARTUP_TIMEOUT_SECONDS = 10.0


def run_check(
    base_url: str,
    output_dir: Path = Path("reports/latest"),
    client: httpx.Client | None = None,
) -> RunReport:
    """Read a local OpenAPI spec, plan tests, run them once, and write a report."""
    local_base_url = ensure_local_base_url(base_url)
    owns_client = client is None
    http_client = client or httpx.Client(follow_redirects=False, timeout=_REQUEST_TIMEOUT_SECONDS)

    try:
        plan = plan_from_spec(local_base_url, client=http_client)
        results = execute_plan(plan, client=http_client)
        report = build_report(plan, results)
        write_report(report, output_dir)
        return report
    finally:
        if owns_client:
            http_client.close()


def plan_from_spec(base_url: str, client: httpx.Client | None = None) -> TestPlan:
    """Fetch the OpenAPI document, discover samples, and build the plan (read-only).

    Shared by ``run_check`` (Brick 0/1 CLI) and the durable workflow's
    ``build_plan`` activity so both always derive the identical plan — and
    therefore the identical plan hash — from the same target. Raises
    ``CheckerError`` for anything structurally wrong with the target; that is
    a deterministic failure the caller must not blindly retry.
    """
    local_base_url = ensure_local_base_url(base_url)
    owns_client = client is None
    http_client = client or httpx.Client(follow_redirects=False, timeout=_REQUEST_TIMEOUT_SECONDS)

    try:
        spec_document = _fetch_spec(local_base_url, http_client)
        discovery = discover_samples(spec_document, local_base_url, client=http_client)
        return plan_spec(
            spec_document,
            local_base_url,
            samples=discovery.samples,
            discovery_gaps=discovery.gaps,
        )
    finally:
        if owns_client:
            http_client.close()


def run_demo(
    *,
    fixed: bool = False,
    output_dir: Path = Path("reports/latest"),
) -> RunReport:
    """Start the local sample API, run the checker, stop the API, and report."""
    with demo_server(fixed=fixed) as base_url:
        return run_check(base_url, output_dir=output_dir)


@contextmanager
def demo_server(*, fixed: bool = False) -> Iterator[str]:
    """Run the sample API on a free localhost port for the duration of the block."""
    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(bug_mode=not fixed),
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
        )
    )
    thread = threading.Thread(target=_serve, args=(server,), daemon=True)
    thread.start()

    try:
        _wait_until_started(server)
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=_STARTUP_TIMEOUT_SECONDS)


def _serve(server: uvicorn.Server) -> None:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(server.serve())
    finally:
        loop.close()


def _wait_until_started(server: uvicorn.Server) -> None:
    deadline = time.monotonic() + _STARTUP_TIMEOUT_SECONDS
    while not server.started:
        if time.monotonic() >= deadline:
            raise CheckerError("Local sample API did not start within the timeout.")
        time.sleep(0.05)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def persist_report(
    report: RunReport,
    *,
    project_key: str = DEFAULT_PROJECT_KEY,
    kind: str = "cli",
) -> str:
    """Store a completed run so it survives restarts and can be served by the API.

    Returns the stored run id.
    """
    init_database()
    with session_scope() as session:
        tenant = get_tenant(session, DEFAULT_TENANT_SLUG)
        if tenant is None:  # pragma: no cover - init_database seeds the tenant
            raise CheckerError("Default tenant is missing; run init_database first.")
        project = session.scalar(
            select(Project).where(
                Project.tenant_id == tenant.id,
                Project.key == project_key,
            )
        )
        if project is None:
            project = Project(tenant_id=tenant.id, key=project_key, name=project_key)
            session.add(project)
            session.flush()
        run = persist_run(session, project, report, kind=kind)
        return run.id


def _fetch_spec(base_url: str, client: httpx.Client) -> SpecDocument:
    url = f"{base_url.rstrip('/')}/openapi.json"
    try:
        response = client.get(url, timeout=_REQUEST_TIMEOUT_SECONDS)
    except httpx.HTTPError as exc:
        raise CheckerError(f"Could not read the OpenAPI spec from {url}: {exc}") from exc

    if response.status_code != 200:
        raise CheckerError(
            f"OpenAPI spec request to {url} returned HTTP {response.status_code}."
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise CheckerError(f"OpenAPI spec at {url} is not valid JSON.") from exc
    if not isinstance(payload, dict):
        raise CheckerError(f"OpenAPI spec at {url} must be a JSON object.")

    try:
        return SpecDocument.from_dict(payload)
    except SpecError as exc:
        raise CheckerError(str(exc)) from exc
