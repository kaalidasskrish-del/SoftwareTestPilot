from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from qa_platform.control_api import create_app
from qa_platform.db_models import Project, Tenant
from qa_platform.service import demo_server, persist_report, run_demo
from qa_platform.storage import session_scope


@pytest.fixture()
def client(isolated_data_dir: Path) -> Iterator[TestClient]:
    with TestClient(create_app()) as test_client:
        yield test_client


def test_health_reports_version_auth_mode_and_database(client: TestClient) -> None:
    payload = client.get("/api/health").json()
    assert payload["status"] == "ok"
    assert payload["auth_mode"] == "local"
    assert payload["database"] == "sqlite"
    assert payload["version"]


def test_default_project_is_listed(client: TestClient) -> None:
    payload = client.get("/api/projects").json()
    keys = [project["key"] for project in payload]
    assert "sample-orders" in keys


def test_project_creation_and_conflict(client: TestClient) -> None:
    created = client.post(
        "/api/projects",
        json={"key": "billing-api", "name": "Billing API", "description": "demo"},
    )
    assert created.status_code == 201
    assert created.json()["key"] == "billing-api"

    duplicate = client.post("/api/projects", json={"key": "billing-api", "name": "again"})
    assert duplicate.status_code == 409

    invalid = client.post("/api/projects", json={"key": "Bad Key!", "name": "x"})
    assert invalid.status_code == 422


def test_unknown_project_returns_404(client: TestClient) -> None:
    assert client.get("/api/projects/nope").status_code == 404


def test_api_report_is_byte_identical_to_the_cli_report(
    client: TestClient, tmp_path: Path
) -> None:
    report = run_demo(fixed=False, output_dir=tmp_path / "report")
    run_id = persist_report(report)

    cli_bytes = (tmp_path / "report" / "report.json").read_text(encoding="utf-8")
    response = client.get(f"/api/runs/{run_id}/report.json")

    assert response.status_code == 200
    assert response.text == cli_bytes, "API and CLI must serve the same report bytes"
    assert json.loads(response.text)["summary"]["failed"] == 3


def test_run_detail_survives_restart_and_carries_the_summary(
    client: TestClient, tmp_path: Path
) -> None:
    report = run_demo(fixed=False, output_dir=tmp_path / "report")
    run_id = persist_report(report)

    from qa_platform.storage import reset_engine

    reset_engine()
    with TestClient(create_app()) as fresh_client:
        payload = fresh_client.get(f"/api/runs/{run_id}").json()

    assert payload["run_id"] == run_id
    assert payload["project_key"] == "sample-orders"
    assert payload["summary"] == {"total": 11, "passed": 8, "failed": 3, "not_run": 0}
    assert len(payload["results"]) == 11


def test_markdown_report_is_served_for_a_run(client: TestClient, tmp_path: Path) -> None:
    report = run_demo(fixed=False, output_dir=tmp_path / "report")
    run_id = persist_report(report)
    response = client.get(f"/api/runs/{run_id}/report.md")
    assert response.status_code == 200
    assert response.text.startswith("# QA Check Report")
    assert "| FAILED | 3 |" in response.text


def test_evidence_endpoint_returns_request_and_response_proof(
    client: TestClient, tmp_path: Path
) -> None:
    report = run_demo(fixed=False, output_dir=tmp_path / "report")
    run_id = persist_report(report)
    failed = [result for result in report.results if result.outcome.value == "failed"]
    assert failed

    payload = client.get(f"/api/runs/{run_id}/results/{failed[0].test_id}/evidence").json()
    assert payload["outcome"] == "failed"
    assert payload["evidence"]["request"]["url"].startswith("http://127.0.0.1:")
    assert payload["evidence"]["response"]["status_code"] is not None
    assert payload["evidence"]["response"]["body"] is not None


def test_evidence_for_unknown_test_is_404(client: TestClient, tmp_path: Path) -> None:
    report = run_demo(fixed=False, output_dir=tmp_path / "report")
    run_id = persist_report(report)
    assert client.get(f"/api/runs/{run_id}/results/no-such-test/evidence").status_code == 404


def test_runs_are_listed_for_the_project(client: TestClient, tmp_path: Path) -> None:
    report = run_demo(fixed=False, output_dir=tmp_path / "report")
    persist_report(report)
    payload = client.get("/api/projects/sample-orders/runs").json()
    assert len(payload) == 1
    assert payload[0]["summary"]["failed"] == 3
    assert payload[0]["spec_sha256"] == report.spec_sha256


def test_api_can_execute_a_run_against_a_live_local_target(
    client: TestClient, tmp_path: Path
) -> None:
    with demo_server(fixed=False) as base_url:
        response = client.post(
            "/api/projects/sample-orders/runs",
            json={"base_url": base_url},
        )
    assert response.status_code == 201
    payload = response.json()
    assert payload["summary"]["failed"] == 3
    assert payload["run_id"]


def test_api_rejects_non_local_targets(client: TestClient) -> None:
    response = client.post(
        "/api/projects/sample-orders/runs",
        json={"base_url": "https://api.example.com"},
    )
    assert response.status_code == 400
    assert "localhost" in response.json()["detail"]


def test_unknown_tenant_header_is_rejected(client: TestClient) -> None:
    assert client.get("/api/projects", headers={"X-Tenant": "ghost"}).status_code == 404


def test_tenants_cannot_see_each_others_projects_and_runs(
    client: TestClient, tmp_path: Path
) -> None:
    report = run_demo(fixed=False, output_dir=tmp_path / "report")
    run_id = persist_report(report)

    with session_scope() as session:
        session.add(Tenant(slug="acme", name="Acme Corp"))
        session.flush()
        acme = session.scalar(select(Tenant).where(Tenant.slug == "acme"))
        assert acme is not None
        session.add(Project(tenant_id=acme.id, key="acme-api", name="Acme API"))

    acme_projects = client.get("/api/projects", headers={"X-Tenant": "acme"}).json()
    assert [project["key"] for project in acme_projects] == ["acme-api"]

    # The default tenant's run must be invisible to another tenant.
    assert (
        client.get(f"/api/runs/{run_id}", headers={"X-Tenant": "acme"}).status_code == 404
    )
    assert client.get(f"/api/runs/{run_id}").status_code == 200


def test_api_key_is_required_when_configured(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QA_API_KEY", "sekret")
    with TestClient(create_app()) as secured:
        assert secured.get("/api/health").status_code == 401
        assert (
            secured.get("/api/health", headers={"X-API-Key": "wrong"}).status_code == 401
        )
        allowed = secured.get("/api/health", headers={"X-API-Key": "sekret"})
        assert allowed.status_code == 200
        assert allowed.json()["auth_mode"] == "api_key"


def test_traceability_links_requirements_to_tests_and_outcomes(
    client: TestClient, tmp_path: Path
) -> None:
    report = run_demo(fixed=False, output_dir=tmp_path / "report")
    persist_report(report)

    created = client.post(
        "/api/projects/sample-orders/requirements",
        json={
            "key": "req-missing-order",
            "text": "Requesting a missing order must return HTTP 404.",
            "source": "README.md",
        },
    )
    assert created.status_code == 201

    not_found_case = next(
        result for result in report.results if result.check == "documented_not_found"
    )
    linked = client.post(
        "/api/projects/sample-orders/requirements/req-missing-order/tests",
        json={"test_key": not_found_case.test_id},
    )
    assert linked.status_code == 201
    assert linked.json()["test_keys"] == [not_found_case.test_id]

    matrix = client.get("/api/projects/sample-orders/traceability").json()
    assert matrix["run_count"] == 1
    requirement = matrix["requirements"][0]
    assert requirement["key"] == "req-missing-order"
    assert requirement["tests"][0]["latest_outcome"] == "failed"
    assert any(
        test["test_key"] != not_found_case.test_id for test in matrix["unlinked_tests"]
    )


def test_linking_an_unknown_test_is_404(client: TestClient) -> None:
    client.post(
        "/api/projects/sample-orders/requirements",
        json={"key": "req-x", "text": "Something must happen."},
    )
    response = client.post(
        "/api/projects/sample-orders/requirements/req-x/tests",
        json={"test_key": "missing"},
    )
    assert response.status_code == 404


def test_ui_bundle_is_served_with_executable_mime_types(client: TestClient) -> None:
    """Regression: Windows maps .js to text/plain, which browsers refuse to execute."""
    import re

    from qa_platform.control_api import _UI_INDEX

    if not _UI_INDEX.is_file():
        pytest.skip("UI bundle not built (run `npm run build` in ui/)")

    index = client.get("/")
    assert index.status_code == 200
    match = re.search(r'(?:src|href)="([^"]+\.(?:js|css))"', index.text)
    assert match, "index.html does not reference a bundle asset"

    asset = client.get(match.group(1))
    assert asset.status_code == 200
    content_type = asset.headers.get("content-type", "")
    if match.group(1).endswith(".js"):
        assert content_type.startswith("application/javascript"), content_type
    else:
        assert content_type.startswith("text/css"), content_type


def test_ui_assets_are_never_served_from_a_stale_conditional_response(
    client: TestClient,
) -> None:
    """A cached 304 must not resurrect a bundle that was cached with a bad type."""
    import re

    from qa_platform.control_api import _UI_INDEX

    if not _UI_INDEX.is_file():
        pytest.skip("UI bundle not built (run `npm run build` in ui/)")

    index = client.get("/")
    match = re.search(r'src="([^"]+\.js)"', index.text)
    assert match, "index.html does not reference a script"

    asset = client.get(match.group(1))
    etag = asset.headers.get("etag")
    assert etag

    revalidated = client.get(match.group(1), headers={"If-None-Match": etag})
    assert revalidated.status_code == 200
    assert revalidated.headers["content-type"].startswith("application/javascript")
    assert revalidated.headers.get("cache-control") == "no-cache"
