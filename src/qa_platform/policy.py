from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from .models import EnvironmentKind, HttpMethod, RiskLevel

_DESTRUCTIVE_PATH_MARKERS = (
    "cancel",
    "refund",
    "payment",
    "charge",
    "reset",
    "destroy",
    "deactivate",
    "delete",
    "purge",
    "wipe",
)


class PolicyDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    risk: RiskLevel
    requires_approval: bool
    allowed: bool = True
    reason: str


def classify_request(
    method: HttpMethod,
    path: str,
    environment: EnvironmentKind = EnvironmentKind.TEST,
) -> PolicyDecision:
    """Classify an API request for execution policy.

    This is deterministic policy code. It is intentionally not an LLM call:
    only this function decides whether an action needs approval or is denied.
    """
    normalized_path = path.lower()
    safe_method = method in (HttpMethod.GET, HttpMethod.HEAD, HttpMethod.OPTIONS)
    destructive_marker = any(
        marker in normalized_path for marker in _DESTRUCTIVE_PATH_MARKERS
    )

    if safe_method:
        return PolicyDecision(
            risk=RiskLevel.L0_READ_ONLY,
            requires_approval=False,
            allowed=True,
            reason="Read-only operation.",
        )

    if method == HttpMethod.DELETE or destructive_marker:
        if environment == EnvironmentKind.PRODUCTION:
            return PolicyDecision(
                risk=RiskLevel.L3_PRODUCTION_IMPACTING,
                requires_approval=True,
                allowed=False,
                reason="Destructive operation is denied in production by default.",
            )
        return PolicyDecision(
            risk=RiskLevel.L2_DESTRUCTIVE,
            requires_approval=True,
            allowed=True,
            reason="Destructive operation requires explicit approval.",
        )

    if environment in (EnvironmentKind.STAGING, EnvironmentKind.PRODUCTION):
        return PolicyDecision(
            risk=RiskLevel.L1_REVERSIBLE,
            requires_approval=True,
            allowed=True,
            reason="Write operation outside a test environment requires approval.",
        )

    return PolicyDecision(
        risk=RiskLevel.L1_REVERSIBLE,
        requires_approval=False,
        allowed=True,
        reason="Reversible write in an isolated test environment.",
    )
