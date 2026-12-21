from __future__ import annotations

import hashlib
import json
from typing import Any

from .models import TestPlan


def canonical_json(value: Any) -> str:
    """Serialize a value into stable JSON for hashing and comparison."""
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def compute_plan_hash(plan: TestPlan) -> str:
    """Hash the planned checks so approval and evidence can be bound to them.

    Only the spec identity and the cases are hashed: the target URL and the
    generation timestamp are bound separately, so the same checks always hash
    to the same value.
    """
    payload = plan.model_dump(mode="json")
    stable = {
        "spec_sha256": payload["spec_sha256"],
        "cases": payload["cases"],
    }
    return sha256_hex(canonical_json(stable))
