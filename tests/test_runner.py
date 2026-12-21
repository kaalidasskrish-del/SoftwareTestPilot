from __future__ import annotations

import httpx
import pytest

from qa_platform.models import (
    ApiRequest,
    HttpMethod,
    TestCase,
    TestOutcome,
    TestPlan,
)
from qa_platform.runner import execute_plan


def _plan(cases: list[TestCase]) -> TestPlan:
    return TestPlan(
        spec_title="unit",
        spec_version="1.0.0",
        spec_sha256="0" * 64,
        base_url="http://127.0.0.1:9",
        cases=cases,
    )


def _case(**overrides: object) -> TestCase:
    payload: dict[str, object] = {
        "id": "case-1",
        "name": "unit case",
        "operation": "GET /things",
        "check": "valid_response",
        "description": "unit case",
        "request": ApiRequest(method=HttpMethod.GET, path="/things"),
        "expected_status": 200,
    }
    payload.update(overrides)
    return TestCase(**payload)  # type: ignore[arg-type]


def _client(handler: object) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


def test_passes_when_status_and_schema_match() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": 1})

    case = _case(
        expected_response_schema={
            "type": "object",
            "required": ["id"],
            "properties": {"id": {"type": "integer"}},
        }
    )
    results = execute_plan(_plan([case]), client=_client(handler))
    assert results[0].outcome == TestOutcome.PASSED
    assert results[0].evidence is not None
    assert results[0].evidence.response is not None
    assert results[0].evidence.response.status_code == 200
    assert results[0].evidence.request is not None
    assert results[0].evidence.request.url == "http://127.0.0.1:9/things"


def test_fails_on_status_mismatch_with_evidence() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": 1})

    case = _case(expected_status=404, expected_response_schema=None)
    results = execute_plan(_plan([case]), client=_client(handler))
    result = results[0]
    assert result.outcome == TestOutcome.FAILED
    assert "HTTP 404" in result.expected
    assert result.actual == "HTTP 200"
    assert result.evidence is not None and result.evidence.response is not None
    assert result.evidence.response.status_code == 200


def test_fails_on_response_schema_violation() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "not-an-int"})

    case = _case(
        expected_response_schema={
            "type": "object",
            "required": ["customer_name"],
            "properties": {"customer_name": {"type": "string"}},
        }
    )
    results = execute_plan(_plan([case]), client=_client(handler))
    result = results[0]
    assert result.outcome == TestOutcome.FAILED
    assert "customer_name" in (result.reason or "")


def test_not_run_case_keeps_its_reason_without_a_request() -> None:
    case = _case(request=None, expected_status=None, not_run_reason="No sample data.")
    results = execute_plan(_plan([case]), client=_client(lambda request: httpx.Response(500)))
    result = results[0]
    assert result.outcome == TestOutcome.NOT_RUN
    assert result.reason == "No sample data."
    assert result.evidence is None


def test_transport_failure_is_not_run_with_a_reason_and_no_retry() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectError("connection refused", request=request)

    results = execute_plan(_plan([_case()]), client=_client(handler))
    assert attempts == 1, "a failing test must never be retried"
    assert results[0].outcome == TestOutcome.NOT_RUN
    assert "connection refused" in (results[0].reason or "")


def test_each_case_is_executed_exactly_once_in_plan_order() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json={})

    cases = [
        _case(id="a", request=ApiRequest(method=HttpMethod.GET, path="/a")),
        _case(id="b", request=ApiRequest(method=HttpMethod.GET, path="/b")),
        _case(id="c", request=ApiRequest(method=HttpMethod.GET, path="/c")),
    ]
    results = execute_plan(_plan(cases), client=_client(handler))
    assert seen == ["/a", "/b", "/c"]
    assert [result.test_id for result in results] == ["a", "b", "c"]
    assert all(result.outcome == TestOutcome.PASSED for result in results)


def test_rejects_non_local_targets_before_sending_any_request() -> None:
    from qa_platform.errors import CheckerError

    plan = _plan([_case()])
    plan.base_url = "https://api.example.com"
    with pytest.raises(CheckerError, match="localhost"):
        execute_plan(plan, client=_client(lambda request: httpx.Response(200)))


def test_path_parameters_are_url_encoded() -> None:
    captured: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request.url.raw_path.decode())
        return httpx.Response(200, json={})

    case = _case(
        request=ApiRequest(
            method=HttpMethod.GET,
            path="/orders/{order_id}",
            path_params={"order_id": "999999"},
        )
    )
    execute_plan(_plan([case]), client=_client(handler))
    assert captured == ["/orders/999999"]
