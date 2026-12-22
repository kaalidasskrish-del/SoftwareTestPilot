"""Run-level deterministic risk policy for Brick 2 (acceptance G9).

Maps Brick 0's per-request verdict (``policy.classify_request``) onto the
three actions the durable workflow can take:

- ``EXECUTE``             — safe enough to run without a human.
- ``APPROVAL_REQUIRED``   — runs only after a named human approves.
- ``BLOCKED``             — never runs; recorded as NOT RUN with the reason.

This module is pure decision code: no I/O, no clocks, no LLM calls. The same
input always yields the same decision, which is what makes it safe to
re-evaluate inside a Temporal workflow during replay.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from .models import EnvironmentKind, HttpMethod, RiskLevel
from .policy import classify_request


class RunAction(StrEnum):
    EXECUTE = "execute"
    APPROVAL_REQUIRED = "approval_required"
    BLOCKED = "blocked"


class ActionDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: RunAction
    risk: RiskLevel
    requires_approval: bool
    allowed: bool
    reason: str


def decide_test_action(
    method: HttpMethod,
    path: str,
    environment: EnvironmentKind = EnvironmentKind.TEST,
) -> ActionDecision:
    """Decide how the workflow may treat one planned test. Deterministic, no LLM."""
    verdict = classify_request(method, path, environment)
    if not verdict.allowed:
        action = RunAction.BLOCKED
    elif verdict.requires_approval:
        action = RunAction.APPROVAL_REQUIRED
    else:
        action = RunAction.EXECUTE
    return ActionDecision(
        action=action,
        risk=verdict.risk,
        requires_approval=verdict.requires_approval,
        allowed=verdict.allowed,
        reason=verdict.reason,
    )
