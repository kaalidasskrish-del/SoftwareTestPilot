"""Durable run-check workflow (Brick 2, Step C).

Sequence: record the start → build the plan → for each planned test apply the
deterministic risk policy (execute / require a human approval / block) →
persist the run with every result.

The workflow performs no I/O itself: each step is an activity, so a worker
restart replays history and reaches the same state. Three rules live here
rather than being left to chance:

- a planned test is executed at most once — ``execute_test`` is scheduled
  with ``maximum_attempts=1``, so a failed test is never retried (G3);
- approval verdicts come from the database via ``check_approval``; the signal
  is only a wake-up, so a lost signal delays a run but can never falsify a
  decision (G1/G2);
- cancellation and blocking never leave a gap: every planned test ends with
  PASSED, FAILED or NOT RUN plus a reason (rule 6).

Nothing here may be decided by an LLM: policy comes from ``risk_policy``
(pure, deterministic code) and approvals from named humans.
"""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from ..models import TestCase, TestPlan, TestResult
    from ..risk_policy import RunAction, decide_test_action
    from ..runner import not_run_result
    from .contracts import (
        ApprovalCheck,
        ApprovalRequest,
        ApprovalSignal,
        ApprovalState,
        ApprovalVerdict,
        ExecuteTestRequest,
        FinalizeRunRequest,
        FinalizeRunResult,
        PlanBundle,
        PlannedTest,
        PolicyDecisionRecord,
        RunCheckResult,
        RunContext,
        RunStartRequest,
        bundle_from_plan,
    )

# Infrastructure activities: bounded retries with backoff, because a database
# blip should not kill a run. Never unbounded — a run must always terminate.
_INFRA_RETRY = RetryPolicy(
    maximum_attempts=5,
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=30),
)
# G3: a test is executed exactly once. Its outcome — pass or fail — is final.
_TEST_RETRY = RetryPolicy(maximum_attempts=1)
_ACTIVITY_TIMEOUT = timedelta(minutes=5)


def _remaining_not_run(
    cases: dict[str, TestCase],
    planned_tests: list[PlannedTest],
    reason: str,
) -> list[TestResult]:
    """Record every not-yet-processed test as NOT RUN with the given reason."""
    return [not_run_result(cases[planned.test_id], reason) for planned in planned_tests]


@workflow.defn
class RunCheckWorkflow:
    """Run every planned test exactly once, gated by policy and human approval."""

    def __init__(self) -> None:
        self._cancelled = False
        # approval_id -> latest human decision. Membership is the wake-up
        # condition only; the verdict itself always comes from the database.
        self._decisions: dict[str, ApprovalSignal] = {}

    @workflow.run
    async def run(self, request: RunStartRequest) -> RunCheckResult:
        context = await workflow.execute_activity(
            "record_run_started",
            request,
            result_type=RunContext,
            retry_policy=_INFRA_RETRY,
            start_to_close_timeout=_ACTIVITY_TIMEOUT,
        )
        plan = await workflow.execute_activity(
            "build_plan",
            request,
            result_type=TestPlan,
            retry_policy=_INFRA_RETRY,
            start_to_close_timeout=_ACTIVITY_TIMEOUT,
        )
        bundle = bundle_from_plan(plan)
        cases = {case.id: case for case in plan.cases}

        results: list[TestResult] = []
        policy_decisions: list[PolicyDecisionRecord] = []
        executed = 0
        approval_required = 0
        blocked = 0

        for index, planned in enumerate(bundle.tests):
            if self._cancelled:
                results.extend(
                    _remaining_not_run(
                        cases, bundle.tests[index:], "run cancelled by the operator"
                    )
                )
                break

            case = cases[planned.test_id]
            if case.request is not None:
                decision = decide_test_action(
                    case.request.method, case.request.path, request.environment
                )
                if decision.action == RunAction.BLOCKED:
                    blocked += 1
                    policy_decisions.append(
                        PolicyDecisionRecord(
                            test_id=case.id,
                            action=decision.action,
                            risk=decision.risk,
                            reason=decision.reason,
                        )
                    )
                    results.append(
                        not_run_result(
                            case,
                            f"blocked by the deterministic risk policy: {decision.reason}",
                        )
                    )
                    continue
                if decision.action == RunAction.APPROVAL_REQUIRED:
                    approval_required += 1
                    granted, reason = await self._wait_for_approval(
                        context, bundle, case, request
                    )
                    if not granted:
                        results.append(not_run_result(case, reason))
                        continue

            result = await workflow.execute_activity(
                "execute_test",
                ExecuteTestRequest(test=case, base_url=bundle.base_url),
                result_type=TestResult,
                retry_policy=_TEST_RETRY,
                start_to_close_timeout=_ACTIVITY_TIMEOUT,
            )
            executed += 1
            results.append(result)

        finalized = await workflow.execute_activity(
            "finalize_run",
            FinalizeRunRequest(
                workflow_run_id=request.workflow_run_id,
                tenant_slug=context.tenant_slug,
                project_key=context.project_key,
                kind=request.kind,
                plan=plan,
                results=results,
                policy_decisions=policy_decisions,
            ),
            result_type=FinalizeRunResult,
            retry_policy=_INFRA_RETRY,
            start_to_close_timeout=_ACTIVITY_TIMEOUT,
        )
        return RunCheckResult(
            run_id=finalized.run_id,
            summary=finalized.summary,
            executed=executed,
            approval_required=approval_required,
            blocked=blocked,
        )

    async def _wait_for_approval(
        self,
        context: RunContext,
        bundle: PlanBundle,
        case: TestCase,
        request: RunStartRequest,
    ) -> tuple[bool, str]:
        """Request approval, wait for a human, then let the database decide.

        The wait is bounded by the approval TTL. Whether it ended by signal or
        by timeout, the verdict is re-read from the database, so the outcome
        depends only on durable state.
        """
        state = await workflow.execute_activity(
            "request_approval",
            ApprovalRequest(
                workflow_run_id=request.workflow_run_id,
                tenant_slug=context.tenant_slug,
                project_key=context.project_key,
                test_id=case.id,
                target_url=bundle.base_url,
                environment=request.environment,
                plan_hash=bundle.plan_hash,
                ttl_seconds=request.approval_ttl_seconds,
            ),
            result_type=ApprovalState,
            retry_policy=_INFRA_RETRY,
            start_to_close_timeout=_ACTIVITY_TIMEOUT,
        )
        try:
            await workflow.wait_condition(
                lambda: state.approval_id in self._decisions or self._cancelled,
                timeout=timedelta(seconds=request.approval_ttl_seconds),
                timeout_summary=f"approval:{state.approval_id}",
            )
        except TimeoutError:
            # No decision before the TTL: fall through to the database verdict.
            pass

        if self._cancelled:
            return False, "run cancelled while waiting for a human approval"

        verdict = await workflow.execute_activity(
            "check_approval",
            ApprovalCheck(
                workflow_run_id=request.workflow_run_id,
                tenant_slug=context.tenant_slug,
                approval_id=state.approval_id,
                test_id=case.id,
                target_url=bundle.base_url,
                environment=request.environment,
                plan_hash=bundle.plan_hash,
            ),
            result_type=ApprovalVerdict,
            retry_policy=_INFRA_RETRY,
            start_to_close_timeout=_ACTIVITY_TIMEOUT,
        )
        if not verdict.valid:
            return False, f"approval not granted: {verdict.reason}"
        return True, "approved"

    @workflow.signal
    def cancel(self) -> None:
        """Operator cancellation: stop and record the rest as NOT RUN."""
        self._cancelled = True

    @workflow.signal
    def approval_decision(self, signal: ApprovalSignal) -> None:
        """A named human decided; only the database verdict is trusted."""
        self._decisions[signal.approval_id] = signal
