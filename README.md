# qa-agent-platform

Governed, evidence-first QA automation platform.

This repository is being built in working bricks. The current brick is **Brick 0: a deterministic API checker** that reads an OpenAPI spec, generates tests, runs them once, and writes evidence-backed reports. AI keys, Temporal, Docker, databases, and dashboards are deliberately not required yet.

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

Run the Brick 0 demo:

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

## Expected Brick 0 result

The demo API has three planted bugs. The report should show exactly three failed checks:

1. Missing order returns HTTP 200 instead of the documented 404.
2. Detail response omits required `customer_name`.
3. Create accepts `quantity = 0` even though the spec says minimum 1.

Run the fixed-mode control to prove the tests pass when the bugs are removed:

```powershell
.\.venv\Scripts\python -m qa_platform demo --fixed
```
