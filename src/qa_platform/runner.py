from __future__ import annotations

import time
from typing import Any

import httpx
from jsonschema import SchemaError, ValidationError, validate

from .errors import CheckerError
from .models import (
    ApiRequest,
    Evidence,
    RecordedRequest,
    RecordedResponse,
    TestCase,
    TestOutcome,
    TestPlan,
    TestResult,
)
from .security import build_local_request_url, ensure_local_base_url

_REQUEST_TIMEOUT_SECONDS = 5.0
_MAX_BODY_PREVIEW_CHARS = 4000


def execute_plan(plan: TestPlan, client: httpx.Client | None = None) -> list[TestResult]:
    """Run every planned test exactly once, in plan order.

    There is deliberately no retry loop here: a failed assertion stays failed.
    """
    base_url = ensure_local_base_url(plan.base_url)
    owns_client = client is None
    http_client = client or httpx.Client(follow_redirects=False, timeout=_REQUEST_TIMEOUT_SECONDS)
    results: list[TestResult] = []

    try:
        for case in plan.cases:
            results.append(_execute_case(case, base_url, http_client))
    finally:
        if owns_client:
            http_client.close()

    return results


def execute_case(case: TestCase, base_url: str, client: httpx.Client | None = None) -> TestResult:
    """Run one planned test exactly once (single-test entry point for Step C).

    Shares ``_execute_case`` with ``execute_plan`` so the durable workflow and
    the Brick 0 CLI produce identical results — including the never-retry rule:
    whatever this single attempt decides is the result.
    """
    local_base_url = ensure_local_base_url(base_url)
    owns_client = client is None
    http_client = client or httpx.Client(follow_redirects=False, timeout=_REQUEST_TIMEOUT_SECONDS)
    try:
        return _execute_case(case, local_base_url, http_client)
    finally:
        if owns_client:
            http_client.close()


def not_run_result(case: TestCase, reason: str) -> TestResult:
    """A NOT RUN result for a case the platform deliberately did not execute.

    The durable workflow uses this for policy blocks, refused approvals and
    operator cancellation, so every planned test still carries an explicit
    outcome and a reason instead of a silent gap (rule 6).
    """
    return TestResult(
        test_id=case.id,
        name=case.name,
        operation=case.operation,
        check=case.check,
        risk=case.risk,
        outcome=TestOutcome.NOT_RUN,
        expected=_expected_text(case),
        actual="Not executed",
        reason=reason,
        evidence=None,
    )


def _execute_case(
    case: TestCase,
    base_url: str,
    client: httpx.Client,
) -> TestResult:
    expected = _expected_text(case)

    if case.request is None:
        return TestResult(
            test_id=case.id,
            name=case.name,
            operation=case.operation,
            check=case.check,
            risk=case.risk,
            outcome=TestOutcome.NOT_RUN,
            expected=expected,
            actual="Not executed",
            reason=case.not_run_reason or "No executable request was planned.",
            evidence=None,
        )

    if case.expected_status is None:
        return TestResult(
            test_id=case.id,
            name=case.name,
            operation=case.operation,
            check=case.check,
            risk=case.risk,
            outcome=TestOutcome.NOT_RUN,
            expected=expected,
            actual="Not executed",
            reason="Planned test has no expected status.",
            evidence=None,
        )

    recorded_request = _recorded_request(case.request, base_url)
    url = recorded_request.url
    started = time.perf_counter()

    try:
        response = client.request(
            case.request.method.value,
            url,
            json=case.request.json_body,
            params=case.request.query_params or None,
            timeout=_REQUEST_TIMEOUT_SECONDS,
        )
    except CheckerError as exc:
        return TestResult(
            test_id=case.id,
            name=case.name,
            operation=case.operation,
            check=case.check,
            risk=case.risk,
            outcome=TestOutcome.NOT_RUN,
            expected=expected,
            actual="Not executed",
            reason=f"Request could not be built safely: {exc}",
            evidence=Evidence(request=recorded_request, response=None),
        )
    except (httpx.HTTPError, ValueError) as exc:
        elapsed_ms = (time.perf_counter() - started) * 1000
        return TestResult(
            test_id=case.id,
            name=case.name,
            operation=case.operation,
            check=case.check,
            risk=case.risk,
            outcome=TestOutcome.NOT_RUN,
            expected=expected,
            actual="Not executed",
            reason=f"Request could not be completed: {type(exc).__name__}: {exc}",
            evidence=Evidence(
                request=recorded_request,
                response=RecordedResponse(
                    elapsed_ms=elapsed_ms,
                    error=f"{type(exc).__name__}: {exc}",
                ),
            ),
        )

    elapsed_ms = (time.perf_counter() - started) * 1000
    body = _response_body(response)
    recorded_response = RecordedResponse(
        status_code=response.status_code,
        content_type=response.headers.get("content-type"),
        body=body,
        elapsed_ms=elapsed_ms,
    )
    evidence = Evidence(request=recorded_request, response=recorded_response)

    if response.status_code != case.expected_status:
        return TestResult(
            test_id=case.id,
            name=case.name,
            operation=case.operation,
            check=case.check,
            risk=case.risk,
            outcome=TestOutcome.FAILED,
            expected=expected,
            actual=f"HTTP {response.status_code}",
            reason=(
                f"Expected HTTP {case.expected_status} but received HTTP {response.status_code}."
            ),
            evidence=evidence,
        )

    if case.expected_response_schema is not None:
        if body is None or not isinstance(body, (dict, list)):
            return TestResult(
                test_id=case.id,
                name=case.name,
                operation=case.operation,
                check=case.check,
                risk=case.risk,
                outcome=TestOutcome.FAILED,
                expected=expected,
                actual=f"HTTP {response.status_code} with a JSON response body",
                reason="Response was not valid JSON where a JSON response was documented.",
                evidence=evidence,
            )
        try:
            validate(instance=body, schema=case.expected_response_schema)
        except ValidationError as exc:
            location = "/".join(str(part) for part in exc.absolute_path) or "<root>"
            return TestResult(
                test_id=case.id,
                name=case.name,
                operation=case.operation,
                check=case.check,
                risk=case.risk,
                outcome=TestOutcome.FAILED,
                expected=expected,
                actual=f"HTTP {response.status_code} with invalid response schema",
                reason=f"Response schema invalid at {location}: {exc.message}",
                evidence=evidence,
            )
        except SchemaError as exc:
            return TestResult(
                test_id=case.id,
                name=case.name,
                operation=case.operation,
                check=case.check,
                risk=case.risk,
                outcome=TestOutcome.NOT_RUN,
                expected=expected,
                actual="Not executed",
                reason=f"Checker generated an invalid response schema: {exc.message}",
                evidence=evidence,
            )

    return TestResult(
        test_id=case.id,
        name=case.name,
        operation=operation_for_case(case),
        check=case.check,
        risk=case.risk,
        outcome=TestOutcome.PASSED,
        expected=expected,
        actual=f"HTTP {response.status_code}",
        reason=None,
        evidence=evidence,
    )


def operation_for_case(case: TestCase) -> str:
    return case.operation


def _expected_text(case: TestCase) -> str:
    if case.expected_status is None:
        return "No execution"
    if case.expected_response_schema is not None:
        return f"HTTP {case.expected_status} with valid documented response schema"
    return f"HTTP {case.expected_status}"


def _recorded_request(request: ApiRequest, base_url: str) -> RecordedRequest:
    url = build_local_request_url(base_url, request.path, request.path_params)
    return RecordedRequest(
        method=request.method,
        url=url,
        json_body=request.json_body,
    )


def _response_body(response: httpx.Response) -> Any:
    content_type = response.headers.get("content-type", "")
    if "json" in content_type.lower():
        try:
            return response.json()
        except ValueError:
            pass
    text = response.text
    if len(text) > _MAX_BODY_PREVIEW_CHARS:
        return text[:_MAX_BODY_PREVIEW_CHARS] + "\n...[truncated]"
    return text
