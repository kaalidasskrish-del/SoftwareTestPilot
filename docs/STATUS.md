# Project Status — Interactive Checklist

**Updated:** 2026-12-22  
**Current brick:** Brick 2 — durable workflow + governance  
**Current status:** Steps A (Alembic) + B (governance core) implemented and verified; 139 tests green locally  
**Next action:** Step C — Temporal SDK, `RunCheckWorkflow`, idempotent activities, `worker` CLI, durable endpoints, time-skipping tests.

**Remote:** `origin` → <https://github.com/santhoshraj12333-glitch/SoftwareTestPilot> (private)  
**CI:** run [`50999308267`](https://github.com/santhoshraj12333-glitch/SoftwareTestPilot/actions/runs/50999308267) — **success** on `cce8dc4` (Step A), Python 3.11 + 3.12, 17/17 steps each. Earlier: [`50990410992`](https://github.com/santhoshraj12333-glitch/SoftwareTestPilot/actions/runs/50990410992) on `cf6deed`. (Step B commit will be verified by a fresh run.)

This file is the source of truth for progress. Any new AI agent must read `AGENTS.md` and this file before continuing.

---

## Completed

- [x] Master plan written (`docs/PLAN.md`).
- [x] Agent handoff instructions written (`AGENTS.md`).
- [x] Repository initialized at `E:\qa-agent-platform`.
- [x] Python project configuration and quality tooling configured.

## Brick 0 — deterministic API checker ✅ gate green

- [x] Sample Orders API with three planted bugs and a bug-free control mode.
- [x] Spec reader, deterministic planner, one-shot runner, localhost enforcement.
- [x] Markdown + JSON reports with PASSED / FAILED / NOT RUN and evidence.
- [x] CLI `demo` and `check` commands.
- [x] Buggy API: exactly 3 FAILED, 0 NOT RUN (`8 passed, 3 failed, 0 not run (total 11)`).
- [x] Fixed control: 0 FAILED (`11 passed, 0 failed, 0 not run`).
- [x] 76 self-tests, `ruff`, `mypy` green.
- [x] GitHub Actions CI with both Brick 0 gates.
- [x] Human reviewed the demo output (approved to continue on 2026-12-21).

## Brick 1 — platform spine

### A. Persistence

- [x] SQLAlchemy models: tenants, projects, environments, requirements, test catalogue, runs, results.
- [x] SQLite by default, PostgreSQL via `QA_DATABASE_URL` (verified live against PostgreSQL 14).
- [x] Evidence stored as JSON objects on disk under `data/evidence/<run_id>/`.
- [x] Canonical report stored verbatim so CLI, API, and UI serve the same bytes.
- [x] Test catalogue deduplicated across runs (same plan → same rows).
- [x] Run survives process restart (tested with a fresh engine + new app instance).

### B. Control plane API

- [x] `GET /api/health` — version, auth mode, database driver.
- [x] Projects: list, create, conflict handling, 404 for unknown keys.
- [x] Environments and run history per project.
- [x] `POST /api/projects/{key}/runs` — executes a check and stores it (localhost only).
- [x] `GET /api/runs/{id}`, `/report.json`, `/report.md` — byte-identical to CLI output.
- [x] Evidence endpoint per test result.
- [x] Requirements CRUD, requirement → test links, traceability matrix.
- [x] Tenant scoping: `X-Tenant` header, unknown tenant → 404, no cross-tenant reads.
- [x] Authorization foundation: optional `QA_API_KEY` → 401 without `X-API-Key`.

### C. Web UI (React + TypeScript + Vite)

- [x] Projects view with creation form.
- [x] Project view: start a check, run history, environments.
- [x] Traceability view: requirements, linked tests, latest outcome, unlinked tests.
- [x] Run view: summary cards, result table, expandable request/response evidence, downloads.
- [x] Tenant selector and health/auth/database chips in the header.
- [x] `tsc --noEmit` + `vite build` clean.

### D. Gates

- [x] A run survives server restart — `test_persisted_run_survives_an_engine_restart`, CI step "Brick 1 gate".
- [x] Same report from CLI, API, and UI — `test_api_report_is_byte_identical_to_the_cli_report` plus verified in the browser (11 total / 8 passed / 3 failed / 0 not run with the same three failures).
- [x] Tenant and authorization foundation in place — `test_tenants_cannot_see_each_others_projects_and_runs`, `test_api_key_is_required_when_configured`.
- [x] Unit tests pass: **100 passed**.
- [x] `ruff check src tests` passes.
- [x] `mypy src` passes (21 files).
- [x] UI bundle served with executable MIME types and no stale conditional responses (two real bugs found and fixed).
- [x] CI gate script reads reports as UTF-8; CLI prints UTF-8 on Windows consoles (encoding fixes + regression tests).
- [x] **GitHub Actions CI genuinely ran green** — run `50990410992` on Python 3.11 and 3.12, all 17 steps each, both Brick 0 gates + Brick 1 restart/parity gate included.
- [x] **Human reviewed the UI — Brick 1 approved (2026-12-22).**

## Brick 2 — durable workflow, risk policy, approvals, audit

Plan: additive-only architecture on top of Brick 1 (never a rewrite). Steps A–D, each committed green.

### Step A — Alembic migrations ✅ gate green

- [x] `alembic` added as a hard dependency; `alembic.ini` + `alembic/env.py` read the URL from `qa_platform.settings` (migrations can never target a different DB than the app).
- [x] Migration `0001_brick1_schema.py` — exact Brick 1 schema (8 tables, 14 indexes, all unique/FK constraints), reviewed by hand.
- [x] Parity gate: `tests/test_migrations.py` proves `create_all` == `alembic upgrade head` (columns, PKs, FKs, uniques, indexes), plus a meta-test that the comparison detects drift, plus a working `downgrade base`.
- [x] `qa_platform db upgrade` CLI — migrate + seed (idempotent, safe to run repeatedly).
- [x] **PostgreSQL proof:** migration ran on a scratch PG database, then schema compared to the live DB → `PG PARITY OK: 8 tables, 64 columns, 19 indexes`.
- [x] Live DB adopted: `alembic stamp 0001` → `0001 (head)`; data intact after stamp (2 runs / 23 results / 23 tests / 1 project / 1 tenant, both runs verified incl. the human's UI run `9a1a8017`); live server still healthy.
- [x] CI lint/type-check now also cover `alembic/` (`ruff check src tests alembic`, `mypy src alembic` — 23 files).
- [x] **106 passed** (102 existing untouched + 4 new), `ruff`, `mypy` green.

### Step B — governance core (audit, approvals, risk policy, contracts) ✅ gate green

- [x] `audit_events` table + `audit.py` (canonical action/actor names, tenant-scoped `record_event`/`list_events`).
- [x] Append-only enforced in `db_models`: `before_update`/`before_delete` listeners raise — update *and* delete attempts proven to fail with the stored row unchanged.
- [x] `approvals` table + `approvals.py`: idempotent `request_approval` (unique per workflow+test), `decide_approval` requires a named human actor (empty/whitespace → refused, G9), tenant-scoped reads/decisions (cross-tenant → not found, G8).
- [x] G2 binding: `approval_is_valid` refuses pending/rejected/expired approvals and any target/environment/plan-hash change; expiry decided after TTL refused + marked expired.
- [x] Every approval request/decision/expiry writes an audit event in the same transaction.
- [x] `risk_policy.py`: `EXECUTE | APPROVAL_REQUIRED | BLOCKED` wrapping Brick 0 `classify_request` — full L0–L3 × environment matrix tested, deterministic, no I/O.
- [x] `workflows/contracts.py`: 7 typed contracts (`extra="forbid"`), lossless JSON round-trips, `bundle_from_plan` + `compute_plan_hash`.
- [x] **G9 static gate**: `tests/test_governance_no_llm.py` AST-checks governance modules import only stdlib/sqlalchemy/pydantic/package.
- [x] Migration `0002_brick2_governance.py` autogenerated against a DB at 0001 (only the 2 new tables detected), hand-reviewed; parity re-verified with all 10 tables.
- [x] Live DB upgraded `0001 → 0002` (`alembic current` → `0002 (head)`, 11 tables), data intact (2/23/23/1/1), live server healthy afterwards.
- [x] **139 passed** (102 pre-Brick-2 + 4 Step A + 33 Step B), `ruff`, `mypy` (29 files) green.

### Step C — Temporal orchestration

- [ ] `temporalio` SDK installed; `RunCheckWorkflow` + idempotent activities.
- [ ] `qa_platform worker` CLI; durable run/approval/cancel endpoints (503 when no client).
- [ ] Time-skipping workflow tests (approval gating, `execute_test` max_attempts=1).

### Step D — integration + delivery

- [ ] Worker restart-recovery + durable approval tests.
- [ ] CI gate step for Brick 2; docs; full gates; push; **observe** Actions on 3.11 + 3.12.

## Bricks 2–6 (not started)

- [ ] Brick 2: Temporal workflow, risk policy, approvals, audit.
- [ ] Brick 3: Requirement Analyst and Test Design agents with evaluations.
- [ ] Brick 4: Playwright UI runner, test data, visual and accessibility checks.
- [ ] Brick 5: failure triage, traceability report, GitHub integration.
- [ ] Brick 6: Automation Author, production hardening, pilot.

---

## Quality gate checklist (run before every commit)

- [x] `python -m pytest` — 139 passed.
- [x] `python -m ruff check src tests alembic` — All checks passed.
- [x] `python -m mypy src alembic` — no issues in 29 source files.
- [x] `cd ui && npm run build` — tsc + vite clean.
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
| Run survives restart | `tests/test_storage.py::test_persisted_run_survives_an_engine_restart` |
| API report equals CLI report byte for byte | `tests/test_control_api.py::test_api_report_is_byte_identical_to_the_cli_report` |
| Tenant isolation and API-key auth | `tests/test_control_api.py` |
| UI serves executable assets | `tests/test_control_api.py::test_ui_bundle_is_served_with_executable_mime_types` |
| CI genuinely ran green (3.11 + 3.12, all steps) | <https://github.com/santhoshraj12333-glitch/SoftwareTestPilot/actions/runs/50990410992> |
| CI gate survives GitHub's `bash -eo pipefail` | commit `cf6deed` (the step exits 1 before the fix, 0 after) |
| Alembic schema == model schema | `tests/test_migrations.py::test_alembic_schema_is_identical_to_the_models` |
| Migration schema == live PostgreSQL schema (8 tables / 64 columns / 19 indexes) | Step A log entry below (scratch-PG upgrade vs live compare, `PG PARITY OK`) |
| Live DB adopted without data loss | `alembic current` → `0001 (head)`; counts 2/23/23/1/1 after stamp |
| Migration downgrade path works | `tests/test_migrations.py::test_alembic_downgrade_removes_every_table` |
| Audit events are append-only (update and delete raise) | `tests/test_audit.py::test_audit_events_cannot_be_updated` / `..._cannot_be_deleted` |
| Approvals bound to target + env + plan hash + expiry | `tests/test_approvals.py::test_validity_requires_every_binding_to_still_match` |
| Approval decisions require a named human, never anonymous | `tests/test_approvals.py::test_decision_requires_a_named_human_actor` |
| Governance code imports no LLM libraries (AST gate) | `tests/test_governance_no_llm.py` |
| Run-level L0–L3 policy matrix is deterministic | `tests/test_risk_policy.py` |
| Live DB at `0002 (head)` with data intact after upgrade | Step B log entry (11 tables, 2/23/23/1/1 unchanged) |

---

## Progress log

- **2026-12-21:** Repository, plan, agent instructions, and project configuration created. Brick 0 implementation started.
- **2026-12-21:** Sample Orders API, spec reader, planner, runner, reporter, and CLI implemented.
- **2026-12-21:** Test suite written (76 tests) covering demo API behavior, spec parsing, planning, runner outcomes, policy, security, reporting, CLI, and the end-to-end planted-bug scenario.
- **2026-12-21:** Fixed lint/type issues found by `ruff` and `mypy`; added `types-jsonschema`, `python -m qa_platform` entry point, and `__main__.py`.
- **2026-12-21:** Brick 0 gates verified: buggy run = 3 FAILED (one per planted bug), fixed control = 0 FAILED, both with 0 NOT RUN. GitHub Actions CI added. Committed as `bd11970`.
- **2026-12-21:** Brick 1 started. Added SQLAlchemy persistence (SQLite default, PostgreSQL verified against a live PostgreSQL 14 server), evidence object storage, and run/test catalogue models.
- **2026-12-21:** Control plane API added: projects, environments, runs, reports, evidence, requirements, links, traceability, tenant scoping, optional API-key auth.
- **2026-12-21:** React + TypeScript + Vite UI built and mounted on the control plane (projects, project, run, evidence, traceability views).
- **2026-12-21:** Two real UI bugs found and fixed during browser verification: Windows serving `.js` as `text/plain`, and stale `304` responses resurrecting a poisoned cache. Both now covered by regression tests.
- **2026-12-21:** Brick 1 gates verified locally: 100 tests, `ruff`, `mypy`, UI build, run-restart survival, CLI/API/UI report parity (browser check showed 11/8/3/0 with the same three failures). Awaiting human review of the UI.
- **2026-12-21:** Honest audit found and fixed two encoding fragilities: (1) the CI gate script read `report.json` without `encoding="utf-8"` (Windows locale decoding corrupted non-ASCII test names and failed the parity assertion); (2) the CLI printed report text through cp1252 stdout, garbling em dashes on Windows consoles. Now `cli._configure_stdout()` forces UTF-8 + `replace`, with regression tests. Full suite re-verified: **102 passed**, `ruff`/`mypy` clean, CI gate script passes locally (exit 0).
- **2026-12-22:** Baseline verification at `f960fa9`: working tree clean; `pytest` 102 passed, `ruff`, `mypy`, UI build, both Brick 0 gates and the Brick 1 gate all green. Running the extracted Brick 1 step under GitHub's real shell (`bash -eo pipefail`) exposed a genuine blocker: `demo --persist` exits 1 by design (3 bugs), so `set -e` aborted the step before the parity script ran — PowerShell could never reproduce this. Fixed in `cf6deed` with the same `set +e`/`set -e` pattern the Brick 0 gate already used (+7 lines, CI file only, zero product code). Verified the committed blob is LF-only so the `PY` heredoc works on the runner.
- **2026-12-22:** Created private remote `origin` → `santhoshraj12333-glitch/SoftwareTestPilot`, pushed `main`. **GitHub Actions run [`50990410992`](https://github.com/santhoshraj12333-glitch/SoftwareTestPilot/actions/runs/50990410992) genuinely completed with `success`** on Python 3.11 and 3.12: 17/17 steps each, both Brick 0 gates, the Brick 1 restart/parity gate, and both report artifacts uploaded (9589 / 9573 bytes). Only annotation: a Node.js 20 deprecation warning on `actions/checkout@v4`, `setup-node@v4`, `setup-python@v5`, `upload-artifact@v4` (maintenance item, not a failure). CI is now real, not theoretical.
- **2026-12-22:** **Brick 1 approved by the human; Brick 2 started.** Environment investigation first: no Docker/podman/Temporal CLI installed → Docker-free local setup selected (tests use `WorkflowEnvironment.start_time_skipping()`/`.start_local()` which auto-download official binaries; manual dev uses `temporal server start-dev`). **Step A (Alembic) done:** migration `0001` autogenerated and hand-reviewed; parity tests added (create_all vs upgrade head, drift meta-test, downgrade, `db upgrade` CLI idempotency) → **106 passed**; `ruff`/`mypy` extended to `alembic/`; migration proven on a real PostgreSQL scratch DB (`PG PARITY OK: 8 tables, 64 columns, 19 indexes` vs live); live DB stamped `0001 (head)` with all data intact (2 runs / 23 results / 23 tests — incl. the human's UI-created run `9a1a8017`); live server re-checked healthy after the stamp. Pushed as `cce8dc4`; **CI run [`50999308267`](https://github.com/santhoshraj12333-glitch/SoftwareTestPilot/actions/runs/50999308267) observed green on 3.11 + 3.12.**
- **2026-12-22:** **Step B (governance core) done.** Added `audit_events` (append-only: `before_update`/`before_delete` listeners raise; tenant-scoped reads), `approvals` (idempotent per workflow+test, decision requires a named human actor, G2 binding on target/environment/plan-hash/expiry, every lifecycle transition audited in-transaction), `risk_policy.py` (`EXECUTE | APPROVAL_REQUIRED | BLOCKED` wrapping Brick 0 `classify_request`, full L0–L3 matrix, deterministic), and `workflows/contracts.py` (7 strict Pydantic contracts + `bundle_from_plan`). Static AST gate proves governance modules import no LLM SDKs (G9). Migration `0002` autogenerated against a DB at 0001 (only the two new tables detected) and applied to live PostgreSQL → `0002 (head)`, 11 tables, data untouched (2/23/23/1/1), server healthy. Full suite: **139 passed**, `ruff`/`mypy` (29 files) green.
