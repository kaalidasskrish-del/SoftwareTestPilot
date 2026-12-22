"""Typed workflow contracts: strict fields and lossless JSON round-trips."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from qa_platform.models import (
    ApiRequest,
    EnvironmentKind,
    HttpMethod,
    RiskLevel,
    RunSummary,
    TestCase,
    TestPlan,
)
from qa_platform.plan_hash import compute_plan_hash
from qa_platform.workflows.contracts import (
    ApprovalCheck,
    ApprovalRequest,
    ApprovalSignal,
    ApprovalState,
    ApprovalVerdict,
    DecisionBody,
    ExecuteTestRequest,
    FinalizeRunRequest,
    FinalizeRunResult,
    PlanBundle,
    PlannedTest,
    PolicyDecisionRecord,
    RunCheckInput,
    RunCheckResult,
    RunContext,
    RunStartRequest,
    StartRunBody,
    bundle_from_plan,
)


def _round_trip(model):
    restored = type(model).model_validate_json(model.model_dump_json())
    assert restored == model
    return restored


def test_run_check_input_round_trips() -> None:
    _round_trip(
        RunCheckInput(
            tenant_slug="default",
            project_key="sample-orders",
            base_url="http://127.0.0.1:9000",
            environment=EnvironmentKind.STAGING,
            approval_ttl_seconds=3600,
        )
    )


def test_plan_bundle_round_trips_with_optional_fields() -> None:
    bundle = PlanBundle(
        spec_title="Orders",
        spec_version="1.0",
        spec_sha256="f" * 64,
        plan_hash="a" * 64,
        base_url="http://127.0.0.1:9000",
        tests=[
            PlannedTest(
                test_id="orders.create.valid",
                name="create valid order",
                operation="POST /orders",
                check="returns_201",
                risk=RiskLevel.L1_REVERSIBLE,
                method=HttpMethod.POST,
                path="/orders",
            ),
            PlannedTest(
                test_id="orders.delete.unsupported",
                name="delete unsupported",
                operation="DELETE /orders/{id}",
                check="unsupported_method",
                method=None,
                path=None,
                not_run_reason="Unsupported method DELETE for this brick.",
            ),
        ],
    )
    restored = _round_trip(bundle)
    assert restored.tests[1].method is None
    assert restored.tests[1].not_run_reason is not None


def test_approval_contracts_round_trip() -> None:
    _round_trip(
        ApprovalRequest(
            workflow_run_id="wf-1",
            tenant_slug="default",
            project_key="sample-orders",
            test_id="orders.create.valid",
            target_url="http://127.0.0.1:9000",
            environment=EnvironmentKind.TEST,
            plan_hash="a" * 64,
        )
    )
    _round_trip(
        ApprovalState(
            approval_id="id-1",
            test_id="orders.create.valid",
            status="pending",
            expires_at="2026-12-22T12:30:00+00:00",
        )
    )
    _round_trip(
        ApprovalSignal(approval_id="id-1", approved=True, actor="alice", reason="ok")
    )


def test_execute_and_result_contracts_round_trip() -> None:
    case = TestCase(
        id="orders.get.missing",
        name="missing order returns 404",
        operation="GET /orders/{order_id}",
        check="returns_404",
        description="d",
        request=ApiRequest(method=HttpMethod.GET, path="/orders/{order_id}"),
        risk=RiskLevel.L0_READ_ONLY,
    )
    _round_trip(ExecuteTestRequest(test=case, base_url="http://127.0.0.1:9000"))
    _round_trip(
        RunCheckResult(
            run_id="run-1",
            summary=RunSummary(total=11, passed=8, failed=3, not_run=0),
            executed=9,
            approval_required=2,
            blocked=0,
        )
    )


def test_contracts_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        RunCheckInput.model_validate(
            {
                "tenant_slug": "default",
                "project_key": "sample-orders",
                "base_url": "http://127.0.0.1:9000",
                "bogus_field": 1,
            }
        )
    with pytest.raises(ValidationError):
        ApprovalSignal.model_validate(
            {"approval_id": "x", "approved": True, "actor": "a", "extra": "nope"}
        )


def test_run_check_input_rejects_a_tiny_ttl() -> None:
    with pytest.raises(ValidationError):
        RunCheckInput(
            tenant_slug="default",
            project_key="sample-orders",
            base_url="http://127.0.0.1:9000",
            approval_ttl_seconds=5,
        )


def _sample_plan() -> TestPlan:
    return TestPlan(
        spec_title="Orders",
        spec_version="1.0",
        spec_sha256="f" * 64,
        base_url="http://127.0.0.1:9000",
        cases=[
            TestCase(
                id="orders.create.valid",
                name="create valid",
                operation="POST /orders",
                check="returns_201",
                description="d",
                request=ApiRequest(
                    method=HttpMethod.POST,
                    path="/orders",
                    json_body={"quantity": 2},
                ),
                risk=RiskLevel.L1_REVERSIBLE,
            ),
            TestCase(
                id="orders.delete.unsupported",
                name="delete unsupported",
                operation="DELETE /orders/{id}",
                check="unsupported_method",
                description="d",
                request=None,
                not_run_reason="Unsupported method DELETE for this brick.",
            ),
        ],
    )


def test_bundle_from_plan_maps_cases_and_computes_the_hash() -> None:
    plan = _sample_plan()
    bundle = bundle_from_plan(plan)
    assert bundle.plan_hash == compute_plan_hash(plan)
    assert bundle.spec_sha256 == plan.spec_sha256
    assert bundle.base_url == plan.base_url
    assert [t.test_id for t in bundle.tests] == [c.id for c in plan.cases]
    assert bundle.tests[0].method == HttpMethod.POST
    assert bundle.tests[0].path == "/orders"
    assert bundle.tests[1].method is None
    assert bundle.tests[1].not_run_reason == "Unsupported method DELETE for this brick."


def test_bundle_from_plan_accepts_an_explicit_hash() -> None:
    plan = _sample_plan()
    bundle = bundle_from_plan(plan, plan_hash="explicit")
    assert bundle.plan_hash == "explicit"


def test_run_start_and_context_contracts_round_trip() -> None:
    _round_trip(
        StartRunBody(
            base_url="http://127.0.0.1:9000",
            environment=EnvironmentKind.PRODUCTION,
            approval_ttl_seconds=600,
        )
    )
    _round_trip(
        RunStartRequest(
            tenant_slug="default",
            project_key="sample-orders",
            base_url="http://127.0.0.1:9000",
            workflow_run_id="wf-1",
            started_by="api",
        )
    )
    _round_trip(
        RunContext(
            workflow_run_id="wf-1",
            tenant_id=1,
            project_id=2,
            tenant_slug="default",
            project_key="sample-orders",
        )
    )
    _round_trip(DecisionBody(approved=True, reason="checked the diff"))


def test_approval_verdict_contracts_round_trip() -> None:
    _round_trip(
        ApprovalCheck(
            workflow_run_id="wf-1",
            tenant_slug="default",
            approval_id="a-1",
            test_id="orders.create.valid",
            target_url="http://127.0.0.1:9000",
            environment=EnvironmentKind.TEST,
            plan_hash="a" * 64,
        )
    )
    _round_trip(
        ApprovalVerdict(
            approval_id="a-1",
            test_id="orders.create.valid",
            status="approved",
            valid=True,
            reason="binding matches",
            decided_by="alice",
        )
    )


def test_finalize_and_policy_contracts_round_trip() -> None:
    _round_trip(
        PolicyDecisionRecord(
            test_id="refunds.post.valid",
            action="blocked",
            risk=RiskLevel.L3_PRODUCTION_IMPACTING,
            reason="Destructive operation is denied in production by default.",
        )
    )
    _round_trip(
        FinalizeRunRequest(
            workflow_run_id="wf-1",
            tenant_slug="default",
            project_key="sample-orders",
            plan=_sample_plan(),
            policy_decisions=[
                PolicyDecisionRecord(
                    test_id="refunds.post.valid",
                    action="blocked",
                    risk=RiskLevel.L3_PRODUCTION_IMPACTING,
                    reason="denied",
                )
            ],
        )
    )
    _round_trip(
        FinalizeRunResult(
            run_id="wf-1",
            summary=RunSummary(total=2, passed=1, failed=0, not_run=1),
            already_persisted=True,
        )
    )


def test_step_c_contracts_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        StartRunBody.model_validate(
            {"base_url": "http://127.0.0.1:9000", "bogus": 1}
        )
    with pytest.raises(ValidationError):
        DecisionBody.model_validate({"approved": True, "decided_by": "alice"})
    with pytest.raises(ValidationError):
        ApprovalVerdict.model_validate(
            {
                "approval_id": "a-1",
                "test_id": "t-1",
                "status": "approved",
                "valid": True,
                "reason": "ok",
                "extra": True,
            }
        )
