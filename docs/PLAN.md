# Master Plan: AI Agents for Software Testing

This is the complete build plan. It is intentionally delivered as **working bricks**: each brick produces something real, tested, and reviewable before the next one starts.

> Working name: `qa-agent-platform`  
> Product: a governed, evidence-first QA automation platform.

## 1. Product target

Turn requirements and API/UI details into:

1. Requirement analysis and acceptance criteria.
2. Test design and test data.
3. Deterministic API and browser test execution.
4. Visual and accessibility checks.
5. Evidence-backed failure triage.
6. Reports and CI quality gates.

AI agents assist with reasoning and analysis. Normal code executes tests and decides results. Humans approve risky actions.

## 2. Locked architecture decisions

| Concern | Decision |
|---|---|
| Language | Python 3.11+ for backend and QA engine |
| Backend | FastAPI + Pydantic v2 |
| Agents | PydanticAI, typed structured outputs, citation validation |
| Workflow | Temporal (from Brick 2) for durable runs and approvals |
| API tests | pytest/httpx/Schemathesis-style deterministic checks |
| UI tests | Playwright TypeScript runner |
| Accessibility | axe-core |
| Visual | deterministic screenshot diff; vision models only explain diffs |
| Database | PostgreSQL from Brick 1 (SQLite acceptable only as local dev fallback) |
| Frontend | React + TypeScript + Vite |
| Storage | S3-compatible object storage for evidence |
| Reporting | canonical JSON + Markdown; JUnit XML for CI |
| Not used | LangGraph as orchestrator, separate vector memory, microservices per agent |

## 3. Product capability mapping

| Slide capability | Build order |
|---|---|
| Requirement Analysis Agent | Brick 3 |
| Test Design Agent | Brick 3 |
| Test Data Agent | Brick 4 (deterministic service, optional AI enrichment) |
| UI Testing Agent | Brick 4 (Playwright; AI-assisted authoring, no silent self-healing) |
| API Testing Agent | Brick 0, expanded in Bricks 1–2 |
| Visual & Accessibility Agents | Brick 4 |
| Defect Triage Agent | Brick 5 |
| CI/CD + Reporting Agents | Bricks 5–6 (integration and policy; no autonomous deploy) |
| Human-in-the-loop / Risks / Governance | Bricks 2, 5, 6 |

## 4. Brick 0 — deterministic API checker

**Scope:** the smallest end-to-end proof of the product core. No AI, Temporal, Docker, database, or dashboard.

Deliverables:

1. Local FastAPI sample Orders API with an OpenAPI spec and three planted bugs:
   - Missing order returns 200 instead of 404.
   - Detail response omits required `customer_name`.
   - Create accepts `quantity = 0` although the spec says minimum 1.
2. Spec reader and deterministic test planner.
3. One-at-a-time test runner with request/response evidence.
4. Markdown and JSON reports with PASSED / FAILED / NOT RUN.
5. A fixed-mode control run proving the same tests pass when bugs are fixed.
6. Self-tests for planner, runner, report, and the planted-bug scenario.

Hard rules:

- Only `127.0.0.1` / `localhost`.
- Never retry a failed test.
- The checker never reads the bug list.
- The report never claims a missing result passed.

Gate:

- Buggy API: exactly 3 FAILED tests, one per planted bug; all other generated tests pass.
- Fixed API: 0 FAILED tests.
- Self-tests, lint, and type checks pass.

## 5. Brick 1 — platform spine

Add:

- FastAPI control plane with project, environment, requirement, test, run, and report endpoints.
- PostgreSQL persistence (SQLite fallback for local development).
- Evidence object storage (local directory first, S3-compatible later).
- Minimal React + TypeScript UI: projects, runs, report, and traceability views.
- Run history and reproducibility snapshots (spec hash, tool version, runner version).
- API-level smoke and contract tests.

Gate:

- A run survives server restart.
- The same report is available from CLI, API, and UI.
- Tenant/authorization foundation exists before adding agents.

## 6. Brick 2 — durable workflow and HITL

Add:

- Temporal workflow for plan → approval → execution → triage → report.
- Risk classification L0–L3 and policy engine outside the LLM.
- Approval binding: target, environment, plan hash, expiry, approver identity.
- Audit log, cancellation, resume, idempotency keys, and bounded retries.
- Destructive or production-like actions blocked by default.

Gate:

- Unapproved L2 actions are rejected.
- Expired or changed plans cannot use old approvals.
- Crash recovery resumes without duplicating side effects.
- Assertion failures are never auto-retried.

## 7. Brick 3 — Requirement and Test Design agents

Add:

- Requirement Analyst: acceptance criteria, ambiguities, NFR hints, source citations.
- Test Designer: test intents, coverage matrix, risk-prioritized cases.
- Human ambiguity gate: blocking questions stop planning until answered.
- PydanticAI adapters with model/prompt/schema versioning.
- Evaluation harness and golden datasets for both agents.
- Deterministic coverage and boundary/pairwise tools alongside AI suggestions.

Gate:

- Citations resolve 100%.
- Invalid agent output becomes `needs_review`, never a fake result.
- Live-model evaluations meet baseline thresholds.
- Test execution remains deterministic and independent of the LLM.

## 8. Brick 4 — UI, data, visual, accessibility

Add:

- Playwright TypeScript runner with traces, screenshots, and network capture.
- Synthetic test-data generator with seeds, constraints, PII checks, cleanup.
- Visual diff with approved baselines and dynamic-region masks.
- axe-core accessibility scans and WCAG rule mapping.
- Constrained UI test authoring; any repair is a reviewed suggestion.

Gate:

- Seeded UI, visual, and accessibility defects are found.
- Test data is reproducible and contains no real PII.
- No silent selector healing or weakened assertions.

## 9. Brick 5 — triage, report, and CI

Add:

- Failure signature normalization and clustering.
- Failure Analyst: classification, severity proposal, duplicate candidates, root-cause hypotheses with evidence.
- Bug drafts and optional tracker integration behind approval.
- Traceability matrix: requirement → test → run → result → defect.
- GitHub Actions trigger, check runs, and JUnit export.
- Deterministic quality gate with facts/hypotheses separated in reports.

Gate:

- Golden demo passes 20 consecutive runs.
- Zero critical prompt-injection or authorization failures.
- Every report claim is evidence-linked or labeled hypothesis.

## 10. Brick 6 — Automation Author and hardening

Add:

- Sandboxed test-code authoring that opens reviewed PRs.
- GitHub App, Jira/Linear draft integration, SSO/RBAC, tenant isolation.
- Target verification, egress allowlists, runner isolation, budgets, observability.
- Managed deployment, backups, rollback tests, runbooks, and a real pilot repository.

Gate:

- Pilot works without manual database or server edits.
- Security review passed.
- Rollback is tested.
- No unapproved external write occurs.

## 11. Always-on quality rules

- Every brick ends with automated checks and a real acceptance demo.
- No later brick starts while the current gate is red.
- Normal tests never call a live LLM; live evals are separate, budgeted jobs.
- No failed test is retried to force a pass.
- No report can show green while a required test lacks a result.
- Claims must carry evidence or be explicitly marked as hypotheses.
- Keep the first vertical slice working; never replace it with a demo-only rewrite.

## 12. Solo timeline estimate

| Brick | Focused time |
|---|---|
| Brick 0 | 1–2 days |
| Brick 1 | 1–2 weeks |
| Brick 2 | 1–2 weeks |
| Brick 3 | 2–3 weeks |
| Brick 4 | 2–3 weeks |
| Brick 5 | 2–3 weeks |
| Brick 6 | 3–5 weeks |

Pilot-ready estimate: 3–5 months of consistent solo work. Earlier demo points: after Brick 3 or 4.

## 13. Progress maintenance

The live checklist and log live in `docs/STATUS.md`. A new AI agent should:

1. Read `AGENTS.md`.
2. Read `docs/STATUS.md`.
3. Run the current checks.
4. Continue only the unchecked brick work whose gate is not yet green.
