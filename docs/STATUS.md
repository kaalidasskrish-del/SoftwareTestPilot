# Project Status — Interactive Checklist

**Updated:** 2026-12-21  
**Current brick:** Brick 0 — deterministic API checker  
**Current status:** implementation complete, gates green locally, **waiting for human review**  
**Next action:** human reviews `reports/latest/report.md` and the demo output, then either requests changes or authorizes Brick 1.

This file is the source of truth for progress. Any new AI agent must read `AGENTS.md` and this file before continuing.

---

## Completed

- [x] Master plan written (`docs/PLAN.md`).
- [x] Agent handoff instructions written (`AGENTS.md`).
- [x] Repository initialized at `E:\qa-agent-platform`.
- [x] Python project configuration and quality tooling configured.

## Brick 0 — deterministic API checker

### A. Sample API

- [x] Create local Orders API with in-memory data and OpenAPI spec.
- [x] Seed three deliberate bugs:
  - [x] Missing order returns 200 instead of 404.
  - [x] Detail response omits required `customer_name`.
  - [x] Create accepts `quantity = 0` although spec says minimum 1.
- [x] Provide a bug-free control mode for comparison (`create_app(bug_mode=False)` / `demo --fixed`).
- [x] Expose `GET /health`, `GET /orders`, `GET /orders/{order_id}`, `POST /orders`.

### B. Checker engine

- [x] Read and resolve the local OpenAPI document (`spec.py`, local `$ref` only).
- [x] Generate deterministic tests from spec rules (`planner.py`).
- [x] Enforce localhost-only target address (`security.py`).
- [x] Run each generated test exactly once; never retry a failure (`runner.py`, asserted by tests).
- [x] Record request, response, expected result, and actual result as evidence.
- [x] Return PASSED, FAILED, or NOT RUN for every planned test.

### C. Reports and CLI

- [x] Write `reports/latest/report.md`.
- [x] Write `reports/latest/report.json`.
- [x] CLI `python -m qa_platform demo`.
- [x] CLI `python -m qa_platform check --base-url ...`.
- [x] Demo command starts/stops the local API automatically.
- [x] Summary printed to terminal.

### D. Gates

- [x] Buggy API: exactly 3 FAILED tests, one per planted bug.
      Run: `.\.venv\Scripts\python.exe -m qa_platform demo` → `8 passed, 3 failed, 0 not run (total 11)`, exit code 1.
- [x] Fixed API: 0 FAILED tests.
      Run: `.\.venv\Scripts\python.exe -m qa_platform demo --fixed --output reports/fixed` → `11 passed, 0 failed, 0 not run`, exit code 0.
- [x] No test is silently skipped; NOT RUN always has a reason (unit-tested; demo run has 0 NOT RUN).
- [x] Unit tests pass: `76 passed`.
- [x] `ruff check src tests` passes.
- [x] `mypy src` passes.
- [x] GitHub Actions CI configured (`.github/workflows/ci.yml`) and every step it runs is green locally.
- [ ] **Human reviewed the demo output.** ← only open item for Brick 0

## Bricks 1–6 (not started)

- [ ] Brick 1: platform spine (API, database, saved runs, React shell).
- [ ] Brick 2: Temporal workflow, risk policy, approvals, audit.
- [ ] Brick 3: Requirement Analyst and Test Design agents with evaluations.
- [ ] Brick 4: Playwright UI runner, test data, visual and accessibility checks.
- [ ] Brick 5: failure triage, traceability report, GitHub integration.
- [ ] Brick 6: Automation Author, production hardening, pilot.

---

## Quality gate checklist (run before every commit)

- [x] `python -m pytest` — 76 passed.
- [x] `python -m ruff check src tests` — All checks passed.
- [x] `python -m mypy src` — no issues in 15 source files.
- [x] Demo runs on both buggy and fixed API modes.
- [x] This checklist updated.
- [x] Progress log updated.

---

## Evidence index

| Claim | Where to verify |
|---|---|
| Exactly 3 bugs found, each with request/response proof | `reports/latest/report.md` |
| Same plan passes when bugs are fixed | `reports/fixed/report.md` |
| Planner never reads the bug list | `tests/test_planner.py::test_planner_does_not_read_bug_information` |
| Failures are never retried | `tests/test_runner.py::test_transport_failure_is_not_run_with_a_reason_and_no_retry` |
| Localhost-only targets | `tests/test_security.py` |
| Every planned test gets a verdict or a reason | `tests/test_planner.py::test_every_case_is_executable_or_has_a_reason` |

---

## Progress log

- **2026-12-21:** Repository, plan, agent instructions, and project configuration created. Brick 0 implementation started.
- **2026-12-21:** Sample Orders API, spec reader, planner, runner, reporter, and CLI implemented.
- **2026-12-21:** Test suite written (76 tests) covering demo API behavior, spec parsing, planning, runner outcomes, policy, security, reporting, CLI, and the end-to-end planted-bug scenario.
- **2026-12-21:** Fixed lint/type issues found by `ruff` and `mypy`; added `types-jsonschema`, `python -m qa_platform` entry point, and `__main__.py`.
- **2026-12-21:** Brick 0 gates verified: buggy run = 3 FAILED (one per planted bug), fixed control = 0 FAILED, both with 0 NOT RUN. GitHub Actions CI added. Awaiting human review.
