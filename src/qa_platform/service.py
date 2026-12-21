from __future__ import annotations

import asyncio
import socket
import threading
import time
from pathlib import Path

import httpx
import uvicorn

from .demo_orders_api import create_app
from .discovery import discover_samples
from .errors import CheckerError
from .models import RunReport
from .planner import plan_spec
from .reporting import build_report, write_report
from .runner import execute_plan
from .security import ensure_local_base_url
from .spec import SpecDocument, SpecError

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
        spec_document = _fetch_spec(local_base_url, http_client)
        discovery = discover_samples(spec_document, local_base_url, client=http_client)
        plan = plan_spec(
            spec_document,
            local_base_url,
            samples=discovery.samples,
            discovery_gaps=discovery.gaps,
        )
        results = execute_plan(plan, client=http_client)
        report = build_report(plan, results)
        write_report(report, output_dir)
        return report
    finally:
        if owns_client:
            http_client.close()


def run_demo(
    *,
    fixed: bool = False,
    output_dir: Path = Path("reports/latest"),
) -> RunReport:
    """Start the local sample API, run the checker, stop the API, and report."""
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
        return run_check(base_url, output_dir=output_dir)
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
