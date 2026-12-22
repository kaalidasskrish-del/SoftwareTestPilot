# Agent Working Instructions

This repository is a growing AI-assisted QA automation platform. **Read this file first.** It is the handoff document for any new AI agent so work can resume without losing context.

## Current state

- Project root: `E:\qa-agent-platform`
- Remote: `origin` → <https://github.com/santhoshraj12333-glitch/SoftwareTestPilot> (private, created 2026-12-22).
- CI: **GitHub Actions genuinely green** — run [`50990410992`](https://github.com/santhoshraj12333-glitch/SoftwareTestPilot/actions/runs/50990410992), Python 3.11 + 3.12, 17/17 steps each. Do not claim CI passed for any run you have not actually observed.
- Current phase: **Brick 1 — platform spine (implemented, gates green locally + on GitHub Actions)**
- Open item: **human review of the web UI** (`http://127.0.0.1:8010`) and `reports/latest/report.md`.
- Next action: if the human approves, start Brick 2 (`docs/PLAN.md` §6 — Temporal workflow, risk policy, approvals, audit). If not, fix the requested issues first.
- Do not start a later brick until the current brick's gate is green *and* the human has reviewed the result.
- Last verified commands:
  - `pytest` → 102 passed
  - `ruff check src tests` → clean
  - `mypy src` → clean (21 files)
  - `cd ui && npm run build` → tsc + vite clean
  - `python -m qa_platform demo` → 8 passed / 3 failed / 0 not run (exit 1)
  - `python -m qa_platform demo --fixed` → 11 passed / 0 failed / 0 not run (exit 0)
  - `python -m qa_platform demo --persist` + `serve` → run stored in PostgreSQL, UI shows the same 11/8/3/0 report.
  - CI gate step executed locally under `bash -eo pipefail` → exit 0 (`restart-survival and report-parity OK`).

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
.\.venv\Scripts\python -m ruff check src tests
.\.venv\Scripts\python -m mypy src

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
```

Environment variables (see `.env.example`):

- `QA_DATABASE_URL` — SQLite by default; `postgresql+psycopg://user:pass@host/db` for PostgreSQL.
- `QA_DATA_DIR` — where the SQLite file and `evidence/` live (default `./data`).
- `QA_API_KEY` — when set, every API request must send `X-API-Key`.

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

- Brick 1: platform spine — **done, awaiting human review.**
- Brick 2: Temporal workflow, risk policy, approvals, audit.
- Brick 3: Requirement Analyst and Test Design agents (PydanticAI, structured outputs, evals).
- Brick 4: Playwright UI runner, test data, visual diff, accessibility.
- Brick 5: failure triage, report/traceability, GitHub integration.
- Brick 6: Automation Author and production hardening.

Do not add LangGraph, Docker, Temporal, or AI keys for the current brick. Add them only in the
brick that needs them. PostgreSQL and the React UI already exist (Brick 1).

## Definition of done for a brick

- All code is typed and tested.
- The automated check suite passes locally and in CI.
- The brick's acceptance gate is demonstrated with real output.
- Docs and `docs/STATUS.md` are updated.
- The human has reviewed the result.
