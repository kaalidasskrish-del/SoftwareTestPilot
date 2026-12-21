from __future__ import annotations

import json
from pathlib import Path

from qa_platform.models import (
    Evidence,
    HttpMethod,
    RecordedRequest,
    RecordedResponse,
    RunReport,
    RunSummary,
    TestCase,
    TestOutcome,
    TestPlan,
    TestResult,
)
from qa_platform.reporting import build_report, render_markdown, write_report


def _plan() -> TestPlan:
    return TestPlan(
        spec_title="QA Brick 0 Orders API",
        spec_version="1.0.0",
        spec_sha256="a" * 64,
        base_url="http://127.0.0.1:8000",
        cases=[TestCase(id="c1", name="case", operation="GET /x", check="valid_response", description="d")],
        gaps=["GET /x: no documented 404."],
    )


def _result(outcome: TestOutcome, test_id: str) -> TestResult:
    return TestResult(
        test_id=test_id,
        name=f"case {test_id}",
        operation="GET /x",
        check="valid_response",
        risk="L0",
        outcome=outcome,
        expected="HTTP 200",
        actual="HTTP 200",
        reason=None if outcome == TestOutcome.PASSED else "because",
        evidence=Evidence(
            request=RecordedRequest(method=HttpMethod.GET, url="http://127.0.0.1:8000/x"),
            response=RecordedResponse(status_code=200, body={"ok": True}, elapsed_ms=1.5),
        ),
    )


def test_build_report_counts_every_outcome() -> None:
    results = [
        _result(TestOutcome.PASSED, "p"),
        _result(TestOutcome.FAILED, "f"),
        _result(TestOutcome.NOT_RUN, "n"),
    ]
    report = build_report(_plan(), results)
    assert report.summary == RunSummary(total=3, passed=1, failed=1, not_run=1)
    assert len(report.plan_hash) == 64
    assert report.gaps == ["GET /x: no documented 404."]


def test_markdown_contains_summary_failures_and_evidence() -> None:
    report = build_report(
        _plan(),
        [_result(TestOutcome.PASSED, "p"), _result(TestOutcome.FAILED, "f")],
    )
    markdown = render_markdown(report)
    assert "| FAILED | 1 |" in markdown
    assert "| PASSED | 1 |" in markdown
    assert "case f" in markdown
    assert "Request: `GET http://127.0.0.1:8000/x`" in markdown
    assert "Response: HTTP 200" in markdown
    assert "NOT RUN: no verdict was made" in markdown


def test_not_run_results_always_expose_a_reason() -> None:
    result = _result(TestOutcome.NOT_RUN, "n")
    report = build_report(_plan(), [result])
    markdown = render_markdown(report)
    assert "- Reason: because" in markdown


def test_write_report_creates_markdown_and_json(tmp_path: Path) -> None:
    report = build_report(_plan(), [_result(TestOutcome.FAILED, "f")])
    markdown_path, json_path = write_report(report, tmp_path)

    assert markdown_path == tmp_path / "report.md"
    assert json_path == tmp_path / "report.json"
    assert markdown_path.read_text(encoding="utf-8").startswith("# QA Check Report")

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["summary"]["failed"] == 1
    assert payload["results"][0]["outcome"] == "failed"
    assert payload["results"][0]["evidence"]["request"]["url"].startswith("http://127.0.0.1")
    assert payload["results"][0]["reason"] == "because"


def test_report_never_claims_a_missing_result_passed(tmp_path: Path) -> None:
    report = build_report(_plan(), [_result(TestOutcome.NOT_RUN, "n")])
    payload = json.loads(write_report(report, tmp_path)[1].read_text(encoding="utf-8"))
    assert payload["summary"]["failed"] == 0
    assert payload["summary"]["passed"] == 0
    assert payload["summary"]["not_run"] == 1
    assert payload["results"][0]["outcome"] == "not_run"


def test_render_markdown_accepts_empty_results() -> None:
    report = RunReport(
        title="empty",
        spec_title="s",
        spec_version="1",
        spec_sha256="b" * 64,
        plan_hash="c" * 64,
        base_url="http://127.0.0.1:8000",
        summary=RunSummary(total=0, passed=0, failed=0, not_run=0),
        results=[],
    )
    markdown = render_markdown(report)
    assert "**Total** | **0**" in markdown
