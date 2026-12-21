from __future__ import annotations

from qa_platform.demo_orders_api import create_app
from qa_platform.models import TestCase, TestPlan
from qa_platform.planner import plan_spec
from qa_platform.spec import SpecDocument

_SAMPLES = {
    "/orders": [
        {"id": 1, "item": "Laptop", "quantity": 1, "customer_name": "Ada", "status": "created"},
        {"id": 2, "item": "Keyboard", "quantity": 2, "customer_name": "Grace", "status": "shipped"},
    ]
}


def _plan() -> TestPlan:
    spec = SpecDocument.from_dict(create_app(bug_mode=True).openapi())
    return plan_spec(spec, "http://127.0.0.1:8000", samples=_SAMPLES)


def _case(check: str) -> TestCase:
    matches = [case for case in _plan().cases if case.check == check]
    assert matches, f"no planned case with check {check!r}"
    return matches[0]


def test_every_case_is_executable_or_has_a_reason() -> None:
    for case in _plan().cases:
        if case.request is None:
            assert case.not_run_reason, f"{case.id} has no NOT RUN reason"


def test_plan_has_no_duplicate_ids() -> None:
    ids = [case.id for case in _plan().cases]
    assert len(ids) == len(set(ids))


def test_missing_record_case_uses_a_safe_unknown_identifier() -> None:
    case = _case("documented_not_found")
    assert case.request is not None
    assert case.expected_status == 404
    assert case.request.path_params["order_id"] not in {"1", "2"}


def test_existing_record_case_uses_a_sample_identifier() -> None:
    case = _case("valid_lookup")
    assert case.request is not None
    assert case.expected_status == 200
    assert str(case.request.path_params["order_id"]) in {"1", "2"}


def test_create_plan_includes_minimum_boundary_violation() -> None:
    case = _case("invalid_below_minimum_quantity")
    assert case.request is not None
    assert case.request.json_body is not None
    assert case.request.json_body["quantity"] == 0
    assert case.expected_status == 422


def test_create_plan_includes_missing_required_field_cases() -> None:
    checks = {case.check for case in _plan().cases}
    assert "missing_required_customer_name" in checks
    assert "missing_required_item" in checks
    assert "missing_required_quantity" in checks


def test_valid_create_case_derives_a_documented_body() -> None:
    case = _case("valid_request")
    assert case.request is not None
    body = case.request.json_body
    assert isinstance(body, dict)
    assert body["quantity"] >= 1
    assert body["item"]
    assert body["customer_name"]
    assert case.expected_status == 201


def test_unsupported_operations_become_not_run_with_a_reason() -> None:
    for case in _plan().cases:
        if case.check in {"unsupported_method", "unsupported_required_parameters"}:
            assert case.not_run_reason


def test_plan_records_spec_identity_and_gaps() -> None:
    plan = _plan()
    assert plan.spec_title == "QA Brick 0 Orders API"
    assert len(plan.spec_sha256) == 64
    assert plan.base_url == "http://127.0.0.1:8000"
    assert isinstance(plan.gaps, list)


def test_planner_does_not_read_bug_information() -> None:
    # The planner only sees the OpenAPI document: the same spec always yields
    # the same checks, whether the API is buggy or fixed.
    spec = SpecDocument.from_dict(create_app(bug_mode=True).openapi())
    fixed_spec = SpecDocument.from_dict(create_app(bug_mode=False).openapi())
    buggy_checks = [case.check for case in plan_spec(spec, "http://127.0.0.1:8000").cases]
    fixed_checks = [case.check for case in plan_spec(fixed_spec, "http://127.0.0.1:8000").cases]
    assert buggy_checks == fixed_checks


def test_planned_cases_carry_no_verdict() -> None:
    # A planned case never stores a pass/fail verdict: outcomes are assigned
    # only by the runner, from observed evidence.
    assert "outcome" not in TestCase.model_fields
    case = _case("valid_request")
    assert case.expected_status is not None
    assert case.request is not None
