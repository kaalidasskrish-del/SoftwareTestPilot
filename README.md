# qa-agent-platform

Governed, evidence-first QA automation platform.

This repository is being built in working bricks. Two are implemented:

- **Brick 0 — deterministic API checker.** Reads an OpenAPI spec, generates tests, runs each
  test exactly once, and writes evidence-backed Markdown/JSON reports. No AI key, Temporal,
  Docker, database, or dashboard required.
- **Brick 1 — platform spine.** Persists runs, results, and evidence in SQLite or PostgreSQL,
  exposes them through a control plane API, and serves a React web UI with projects, run
  history, evidence, and traceability.

See:

- `docs/PLAN.md` — full product plan and acceptance gates.
- `docs/STATUS.md` — interactive checklist and current progress.
- `AGENTS.md` — handoff instructions for any new AI agent.

## Quick start

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\python -m pip install -e ".[dev]"
```

Run the tests and quality checks:

```powershell
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\python -m ruff check src tests
.\.venv\Scripts\python -m mypy src
```

Run the Brick 0 demo (no database needed):

```powershell
.\.venv\Scripts\python -m qa_platform demo
```

This starts the local buggy Orders API, runs generated tests once, stops the API, and writes:

- `reports/latest/report.md`
- `reports/latest/report.json`

Check an already-running local API:

```powershell
.\.venv\Scripts\python -m qa_platform check --base-url http://127.0.0.1:8000
```

## Platform spine (Brick 1)

Build the web UI once (Node 18+):

```powershell
cd ui
npm install
npm run build
cd ..
```

Store a run in the database and start the control plane:

```powershell
# optional: use PostgreSQL instead of the default SQLite file
$env:QA_DATABASE_URL = "postgresql+psycopg://user:password@127.0.0.1:5432/qa_platform"

.\\.venv\Scripts\python -m qa_platform demo --persist
.\\.venv\Scripts\python -m qa_platform serve --port 8010
```

Then open <http://127.0.0.1:8010>. The UI shows projects, run history, per-test request and
response evidence, and the requirement → test → run → result traceability matrix.

Useful endpoints:

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | version, auth mode, database driver |
| `GET /api/projects` | tenant-scoped project list |
| `POST /api/projects/{key}/runs` | execute a check against a local target and store it |
| `GET /api/runs/{id}` | the stored report (identical to `report.json`) |
| `GET /api/runs/{id}/report.md` | the Markdown report |
| `GET /api/runs/{id}/results/{test}/evidence` | request/response proof for one test |
| `GET /api/projects/{key}/traceability` | requirement → test → latest outcome |

Set `QA_API_KEY` to require an `X-API-Key` header on every request. Send `X-Tenant` to select a
tenant (default: `default`); resources are never visible across tenants.

## Expected Brick 0 result

The demo API has three planted bugs. The report shows exactly three failed checks:

1. Missing order returns HTTP 200 instead of the documented 404.
2. Detail response omits required `customer_name`.
3. Create accepts `quantity = 0` even though the spec says minimum 1.

Run the fixed-mode control to prove the tests pass when the bugs are removed:

```powershell
.\\.venv\Scripts\python -m qa_platform demo --fixed
```
