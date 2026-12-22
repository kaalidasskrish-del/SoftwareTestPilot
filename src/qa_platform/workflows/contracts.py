"""Typed data contracts passed between the control API, worker and workflow.

Every boundary value is a Pydantic model with ``extra="forbid"`` so an
unknown or misspelled field fails loudly instead of silently defaulting.
Temporal serializes these with ``pydantic_data_converter`` (Step C); plain
JSON round-trips are already covered by tests here.

Nothing in this module executes, approves or decides anything: contracts
carry data only. Decisions belong to ``risk_policy`` (deterministic) and to
named humans (approvals).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ..models import (
    EnvironmentKind,
    HttpMethod,
    RiskLevel,
    RunSummary,
    TestCase,
    TestPlan,
)
from ..plan_hash import compute_plan_hash


class RunCheckInput(BaseModel):
    """Input for starting a durable run."""

    model_config = ConfigDict(extra="forbid")

    tenant_slug: str
    project_key: str
    base_url: str
    environment: EnvironmentKind = EnvironmentKind.TEST
    kind: str = "durable"
    approval_ttl_seconds: int = Field(default=1800, ge=60)


class PlannedTest(BaseModel):
    """One planned test reduced to what policy, approval and audit decisions need."""

    model_config = ConfigDict(extra="forbid")

    test_id: str
    name: str
    operation: str
    check: str
    risk: RiskLevel = RiskLevel.L0_READ_ONLY
    # None means the planner produced no request for this case (a NOT RUN
    # case by design); ``not_run_reason`` then carries why.
    method: HttpMethod | None = None
    path: str | None = None
    not_run_reason: str | None = None


class PlanBundle(BaseModel):
    """Deterministic snapshot of a plan; its hash binds approvals to the exact checks."""

    model_config = ConfigDict(extra="forbid")

    spec_title: str
    spec_version: str
    spec_sha256: str
    plan_hash: str
    base_url: str
    tests: list[PlannedTest] = Field(default_factory=list)


class ApprovalRequest(BaseModel):
    """Activity input: fetch-or-create the pending approval for one planned test."""

    model_config = ConfigDict(extra="forbid")

    workflow_run_id: str
    tenant_slug: str
    project_key: str
    test_id: str
    target_url: str
    environment: EnvironmentKind
    plan_hash: str
    ttl_seconds: int = Field(default=1800, ge=60)
    requested_by: str = "worker"


class ApprovalState(BaseModel):
    """Workflow-visible snapshot of an approval while it waits for a human."""

    model_config = ConfigDict(extra="forbid")

    approval_id: str
    test_id: str
    status: str
    expires_at: str  # ISO-8601 UTC
    decided_by: str | None = None


class ApprovalSignal(BaseModel):
    """Payload of the human decision signal delivered to a waiting workflow."""

    model_config = ConfigDict(extra="forbid")

    approval_id: str
    approved: bool
    actor: str
    reason: str = ""


class ExecuteTestRequest(BaseModel):
    """Activity input: execute exactly one planned test, exactly once."""

    model_config = ConfigDict(extra="forbid")

    test: TestCase
    base_url: str


class RunCheckResult(BaseModel):
    """What a completed durable run reports back to whoever started it."""

    model_config = ConfigDict(extra="forbid")

    run_id: str | None = None
    summary: RunSummary
    executed: int = 0
    approval_required: int = 0
    blocked: int = 0


def bundle_from_plan(plan: TestPlan, *, plan_hash: str | None = None) -> PlanBundle:
    """Map a Brick 1 ``TestPlan`` into the workflow contract (pure helper)."""
    tests: list[PlannedTest] = []
    for case in plan.cases:
        request = case.request
        tests.append(
            PlannedTest(
                test_id=case.id,
                name=case.name,
                operation=case.operation,
                check=case.check,
                risk=case.risk,
                method=request.method if request else None,
                path=request.path if request else None,
                not_run_reason=case.not_run_reason,
            )
        )
    return PlanBundle(
        spec_title=plan.spec_title,
        spec_version=plan.spec_version,
        spec_sha256=plan.spec_sha256,
        plan_hash=plan_hash if plan_hash is not None else compute_plan_hash(plan),
        base_url=plan.base_url,
        tests=tests,
    )
