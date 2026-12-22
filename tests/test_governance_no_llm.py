"""Static gate G9: governance code can never call an LLM.

The audit, approval, risk-policy and workflow modules must import nothing
beyond the standard library, SQLAlchemy, Pydantic, the Temporal SDK (the
durable execution engine — never a model API) and the package itself. If
anyone later adds an LLM SDK (or any other surprise dependency) to the code
that decides, records or orchestrates governance outcomes, this test fails
in CI.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

GOVERNANCE_FILES = (
    "src/qa_platform/audit.py",
    "src/qa_platform/approvals.py",
    "src/qa_platform/risk_policy.py",
    "src/qa_platform/workflows/contracts.py",
    "src/qa_platform/workflows/run_check.py",
    "src/qa_platform/workflows/activities.py",
    "src/qa_platform/db_models.py",
)

_ALLOWED_ROOTS = set(sys.stdlib_module_names) | {
    "__future__",
    "pydantic",
    "qa_platform",
    "sqlalchemy",
    "temporalio",
}


def _absolute_import_roots(path: Path) -> set[str]:
    """Top-level module names imported absolutely (relative imports are internal)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_governance_modules_import_no_llm_libraries() -> None:
    for relative in GOVERNANCE_FILES:
        path = REPO_ROOT / relative
        unexpected = _absolute_import_roots(path) - _ALLOWED_ROOTS
        assert not unexpected, f"{relative} imports unexpected modules: {sorted(unexpected)}"


def test_risk_policy_is_wrapped_around_the_deterministic_classifier() -> None:
    source = (REPO_ROOT / "src/qa_platform/risk_policy.py").read_text(encoding="utf-8")
    # The run-level policy must delegate to Brick 0's deterministic classifier
    # (the import allowlist above is what forbids any LLM SDK dependency).
    assert "classify_request" in source
