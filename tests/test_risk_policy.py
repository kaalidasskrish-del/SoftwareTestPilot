"""Run-level risk policy gates (acceptance G9 + the L0–L3 matrix).

The policy must be deterministic: same input, same decision, no LLM.
"""

from __future__ import annotations

from qa_platform.models import EnvironmentKind, HttpMethod, RiskLevel
from qa_platform.risk_policy import RunAction, decide_test_action


def test_read_only_requests_execute_in_every_environment() -> None:
    for environment in EnvironmentKind:
        decision = decide_test_action(HttpMethod.GET, "/orders", environment)
        assert decision.action == RunAction.EXECUTE, environment
        assert decision.risk == RiskLevel.L0_READ_ONLY
        assert decision.allowed is True


def test_reversible_write_in_test_environment_executes() -> None:
    decision = decide_test_action(HttpMethod.POST, "/orders", EnvironmentKind.TEST)
    assert decision.action == RunAction.EXECUTE
    assert decision.risk == RiskLevel.L1_REVERSIBLE


def test_destructive_write_requires_approval() -> None:
    decision = decide_test_action(HttpMethod.DELETE, "/orders/1", EnvironmentKind.TEST)
    assert decision.action == RunAction.APPROVAL_REQUIRED
    assert decision.risk == RiskLevel.L2_DESTRUCTIVE
    assert decision.requires_approval is True


def test_destructive_path_marker_requires_approval() -> None:
    decision = decide_test_action(HttpMethod.POST, "/orders/1/refunds", EnvironmentKind.TEST)
    assert decision.action == RunAction.APPROVAL_REQUIRED
    assert decision.risk == RiskLevel.L2_DESTRUCTIVE


def test_write_outside_test_environment_requires_approval() -> None:
    for environment in (EnvironmentKind.STAGING, EnvironmentKind.PRODUCTION):
        decision = decide_test_action(HttpMethod.POST, "/orders", environment)
        assert decision.action == RunAction.APPROVAL_REQUIRED, environment
        assert decision.risk == RiskLevel.L1_REVERSIBLE


def test_destructive_write_in_production_is_blocked() -> None:
    decision = decide_test_action(HttpMethod.DELETE, "/orders/1", EnvironmentKind.PRODUCTION)
    assert decision.action == RunAction.BLOCKED
    assert decision.risk == RiskLevel.L3_PRODUCTION_IMPACTING
    assert decision.allowed is False


def test_decisions_are_deterministic() -> None:
    results = [
        decide_test_action(HttpMethod.DELETE, "/orders/1", EnvironmentKind.STAGING)
        for _ in range(5)
    ]
    assert all(item == results[0] for item in results)
    assert results[0].action == RunAction.APPROVAL_REQUIRED


def test_every_decision_carries_a_reason() -> None:
    for method in (HttpMethod.GET, HttpMethod.POST, HttpMethod.DELETE):
        decision = decide_test_action(method, "/orders", EnvironmentKind.TEST)
        assert decision.reason.strip(), method
