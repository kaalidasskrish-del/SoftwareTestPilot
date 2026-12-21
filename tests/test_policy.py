from __future__ import annotations

from qa_platform.models import EnvironmentKind, HttpMethod, RiskLevel
from qa_platform.policy import classify_request


def test_get_requests_are_read_only_and_need_no_approval() -> None:
    decision = classify_request(HttpMethod.GET, "/orders")
    assert decision.risk == RiskLevel.L0_READ_ONLY
    assert decision.requires_approval is False
    assert decision.allowed is True


def test_post_in_test_environment_is_allowed_without_approval() -> None:
    decision = classify_request(HttpMethod.POST, "/orders", EnvironmentKind.TEST)
    assert decision.risk == RiskLevel.L1_REVERSIBLE
    assert decision.requires_approval is False
    assert decision.allowed is True


def test_post_in_staging_requires_approval() -> None:
    decision = classify_request(HttpMethod.POST, "/orders", EnvironmentKind.STAGING)
    assert decision.requires_approval is True
    assert decision.allowed is True


def test_destructive_path_requires_approval() -> None:
    decision = classify_request(HttpMethod.POST, "/orders/refund")
    assert decision.risk == RiskLevel.L2_DESTRUCTIVE
    assert decision.requires_approval is True


def test_delete_in_production_is_denied_by_default() -> None:
    decision = classify_request(HttpMethod.DELETE, "/orders/1", EnvironmentKind.PRODUCTION)
    assert decision.risk == RiskLevel.L3_PRODUCTION_IMPACTING
    assert decision.allowed is False
    assert decision.requires_approval is True


def test_decisions_include_a_human_readable_reason() -> None:
    decision = classify_request(HttpMethod.GET, "/orders")
    assert decision.reason
