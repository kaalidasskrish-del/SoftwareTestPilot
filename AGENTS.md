# Agent Working Instructions

This repository is a growing AI-assisted QA automation platform. **Read this file first.** It is the handoff document for any new AI agent so work can resume without losing context.

## Current state

- Project root: `E:\qa-agent-platform`
- Remote: `origin` → <https://github.com/santhoshraj12333-glitch/SoftwareTestPilot> (private, created 2026-12-22).
- CI: **GitHub Actions genuinely green** — run [`51020657522`](https://github.com/santhoshraj12333-glitch/SoftwareTestPilot/actions/runs/51020657522), Python 3.11 + 3.12, 17/17 steps each (on `9e1c7ed`, Brick 2 Step C). Do not claim CI passed for any run you have not actually observed.
- Current phase: **Brick 2 — durable workflow + governance. Steps A (Alembic), B (governance core), C (Temporal orchestration) and D (integration + delivery) complete. 172 tests green locally; Step D full gates green locally; pushed to remote; GitHub Actions observed green on Python 3.11 + 3.12 with the "Brick 2 gate — durable run executes through Temporal with audit proof" step.**
- Brick 1: **approved by the human (2026-12-22)** — no open items.
- Next action: None (Brick 2 complete). All acceptance criteria G1–G10 verified.
- Do not start a later step until the current step's gate is green.
- Last verified commands:
  - `pytest` → 172 passed (102 pre-Brick-2 + 4 Step A + 33 Step B + 33 Step C)
  - `ruff check src tests alembic scripts` → clean
  - `mypy src alembic` → clean (33 files)
  - `cd ui && npm run build` → tsc + vite clean
  - `python -m qa_platform demo` → 8 passed / 3 failed / 0 not run (exit 1)
  - `python -m qa_platform demo --fixed` → 11 passed / 0 failed / 0 not run (exit 0)
  - `python -m qa_platform demo --persist` + `serve` → run stored in PostgreSQL, UI shows the same 11/8/3/0 report.
  - `serve` smoke (Step C): health 200, `POST .../durable-runs` → 503 with no Temporal running, startup clean.
  - CI gate step executed locally under `bash -eo pipefail` → exit 0 (`restart-survival and report-parity OK`).
  - `python -m alembic upgrade head` on a scratch PostgreSQL DB → `PG PARITY OK: 8 tables, 64 columns, 19 indexes` vs the live DB.
  - `python -m alembic stamp 0001` on the live DB → `0001 (head)`, row counts unchanged (2/23/23/1/1).
  - `python -m alembic upgrade head` (Step B) on the live DB → `0002 (head)`, 11 tables, data intact, server healthy.
  - GitHub Actions run `50999308267` on `cce8dc4` (Step A) → observed `completed/success`, 3.11 + 3.12.
  - GitHub Actions run `51002267731` on `bf86a51` (Step B) → observed `completed/success`, 3.11 + 3.12.
  - GitHub Actions run `51020657522` on `9e1c7ed` (Step C) → observed `completed/success`, 3.11 + 3.12 (Temporal test binaries auto-downloaded on the runner).
  - `python -m scripts/brick2_gate.py` → `durable-run gate OK: 3b448234-ffd6-4645-bbad-a8de797cfccb total=11 passed=8 failed=3 not_run=0` (exit 0)

### Brick 1 layout

- `settings.py` — env-driven configuration (`QA_DATABASE_URL`, `QA_DATA_DIR`, `QA_API_KEY`).
- `storage.py` — engine, sessions, bootstrap seeding (default tenant + `sample-orders` project).
- `db_models.py` — SQLAlchemy models for tenants, projects, environments, requirements, test catalogue, runs, results.
- `persistence.py` — writes a completed `RunReport` plus evidence files.
- `evidence_store.py` — local JSON object store for request/response proof.
- `control_api.py` — FastAPI control plane, tenant scoping, API-key auth, static UI mount.
- `service.py` — `run_check`, `run_demo`, `demo_server`, `persist_report`.
- `cli.py` — `demo`, `check`, `serve` commands (`--persist`, `--project`).
- `ui/` — React + TypeScript + Vite SPA; build output is mounted at `/`.

### Brick 2 layout (Steps A + B + C)

- `alembic.ini`, `alembic/env.py` — migrations; URL always from `qa_platform.settings`.
- `alembic/versions/0001_brick1_schema.py` — exact Brick 1 schema (adopt existing DBs with `alembic stamp 0001`).
- `alembic/versions/0002_brick2_governance.py` — `audit_events` + `approvals`.
- `src/qa_platform/audit.py` — append-only audit writer (immutability listeners live in `db_models.py`).
- `src/qa_platform/approvals.py` — approval lifecycle bound to target + environment + plan hash + expiry.
- `src/qa_platform/risk_policy.py` — run-level `EXECUTE | APPROVAL_REQUIRED | BLOCKED` wrapping `policy.classify_request`.
- `src/qa_platform/workflows/contracts.py` — 16 typed Pydantic contracts (`extra="forbid"`).
- `src/qa_platform/workflows/activities.py` — 6 idempotent activities (DB-first; `CheckerError` → non-retryable).
- `src/qa_platform/workflows/run_check.py` — `RunCheckWorkflow`: policy per test, `execute_test` max_attempts=1, approval verdict re-read from the DB, cancel → remaining NOT RUN.
- `src/qa_platform/temporal_service.py` — `connect()` never raises; unreachable → `None` → endpoints 503.
- `src/qa_platform/worker.py` — `run_worker`/`serve_worker` (exit 2 when Temporal unreachable).
- `scripts/brick2_gate.py` — Step D integration gate: `POST .../durable-runs` → 202, workflow executes planned tests, audit proof, summary + plan hash parity, exactly 1 run row, `run.started`+`run.completed` audit, evidence on every executed row.
- `src/qa_platform/service.py` — `plan_from_spec()` shared by the CLI and the `build_plan` activity (identical plan hash).
- `tests/test_migrations.py`, `test_audit.py`, `test_approvals.py`, `test_risk_policy.py`, `test_contracts.py`, `test_governance_no_llm.py` — Step A/B gates.
- `tests/test_temporal_workflows.py` — time-skipping server: report parity, G4 attempt counter, policy block, cancel, fail-fast.
- `tests/test_workflow_approvals_e2e.py` — real dev server: approve/reject + G7 worker restart parked at the approval gate.
- `tests/test_durable_api.py` — fake Temporal: 503s, typed start, actor/tenant proofs, cancel matrix.
- `tests/test_temporal_service.py` — settings, unreachable degradation, worker CLI exit codes.

## Read in this order

1. `docs/PLAN.md` — the full product plan and acceptance gates.
2. `docs/STATUS.md` — the interactive checklist and latest progress log.
3. `README.md` — how to run the project.
4. Source in `src/qa_platform/`.
5. Tests in `tests/`.

## Non-negotiable rules

1. Code decides test outcomes: PASSED, FAILED, or NOT RUN.
2. AI/LLMs may propose test ideas or explanations, but never decide pass/fail.
3. A failed test is never retried until it passes.
4. Brick 0 tests only `127.0.0.1` / `localhost`.
5. No AI key, Temporal, Docker, database, or dashboard is required for Brick 0.
6. Every planned test must appear in the report as PASSED, FAILED, or NOT RUN with a reason.
7. Report every claim with evidence (request and response) or mark it as a hypothesis.
8. No silent success: a run cannot be reported as passing while a required test has no result.
9. Mark a checklist item complete only after its gate has actually been verified.
10. Keep the repository in a green state: lint, type check, and tests pass.

## Commands

From the repository root on Windows PowerShell:

```powershell
# Setup (once)
python -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\python -m pip install -e ".[dev,postgres]"

# Run the checks
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\python -m ruff check src tests alembic scripts
.\.venv\Scripts\python -m mypy src alembic

# Run Brick 0 demo: starts the local buggy API, runs tests, writes report
.\.venv\Scripts\python -m qa_platform demo

# Run against an already running local API
.\.venv\Scripts\python -m qa_platform check --base-url http://127.0.0.1:8000

# Brick 1: build the web UI (Node 18+, run once per UI change)
cd ui; npm install; npm run build; cd ..

# Brick 1: store a run, then serve the control plane + UI
.\.venv\Scripts\python -m qa_platform demo --persist
.\.venv\Scripts\python -m qa_platform serve --port 8010
# open http://127.0.0.1:8010

# Brick 2: apply Alembic migrations to the configured database, then seed defaults
.\.venv\Scripts\python -m qa_platform db upgrade

# Brick 2: run the durable-run worker (needs a Temporal front end, e.g.
# `temporal server start-dev` in another terminal; tests use the SDK's
# self-contained servers instead — no Docker, no Temporal CLI)
.\.venv\Scripts\python -m qa_platform worker

# Brick 2: run the integration gate script (durable run through Temporal with audit proof)
\.venv\Scripts\python scripts/brick2_gate.py
```

Environment variables (see `.env.example`):

- `QA_DATABASE_URL` — SQLite by default; `postgresql+psycopg://user:pass@host/db` for PostgreSQL.
- `QA_DATA_DIR` — where the SQLite file and `evidence/` live (default `./data`).
- `QA_API_KEY` — when set, every API request must send `X-API-Key`.
- `QA_TEMPORAL_ADDRESS` — Temporal frontend for `serve`/`worker` (default `127.0.0.1:7233`).
- `QA_TEMPORAL_NAMESPACE` — Temporal namespace (default `default`).
- `QA_TEMPORAL_TASK_QUEUE` — task queue shared by the API and the worker (default `qa-platform`).

The demo writes `reports/latest/report.md` and `reports/latest/report.json`.

Brick 1 writes a second copy of every stored run into the database and serves it from
`python -m qa_platform serve` (control plane API at `/api/...`, web UI at `/`).

## Updating progress

- Update `docs/STATUS.md` after every meaningful step.
- Use checkboxes: `[x]` only when verified, `[ ]` when not done.
- Add a dated line under `## Progress log`.
- If a gate fails, leave the box unchecked and record the failure.
- After a green gate, run the full check suite again before committing.

## Planned later phases (do not implement early)

The full plan lives in `docs/PLAN.md`. In order:

- Brick 1: platform spine — **done, approved 2026-12-22.**
- Brick 2: Temporal workflow, risk policy, approvals, audit — **complete (Steps A, B, C, D all done).**
- Brick 3: Requirement Analyst and Test Design agents (PydanticAI, structured outputs, evals).
- Brick 4: Playwright UI runner, test data, visual diff, accessibility.
- Brick 5: failure triage, report/traceability, GitHub integration.
- Brick 6: Automation Author and production hardening.

Do not add LangGraph or AI keys outside the brick that needs them (Brick 3). Docker is never
required: Brick 2 uses the Temporal SDK's self-contained test/dev servers (auto-downloaded
binaries), because this machine has no Docker/podman. PostgreSQL and the React UI already
exist (Brick 1).

## Definition of done for a brick

- All code is typed and tested.
- The automated check suite passes locally and in CI.
- The brick's acceptance gate is demonstrated with real output.
- Docs and `docs/STATUS.md` are updated.
- The human has reviewed the result.
