from __future__ import annotations

import json
from pathlib import Path

from qa_platform.models import RunReport, TestOutcome
from qa_platform.service import run_demo


def _failed_names(report: RunReport) -> list[str]:
    return [result.name for result in report.results if result.outcome == TestOutcome.FAILED]


def test_buggy_api_exposes_exactly_the_three_planted_bugs(tmp_path: Path) -> None:
    report = run_demo(fixed=False, output_dir=tmp_path / "buggy")

    assert report.summary.failed == 3, _failed_names(report)
    assert report.summary.not_run == 0
    assert report.summary.total == report.summary.passed + report.summary.failed

    failed_checks = {
        result.check for result in report.results if result.outcome == TestOutcome.FAILED
    }
    assert failed_checks == {
        "documented_not_found",  # missing order returns 200 instead of 404
        "valid_lookup",  # detail response omits customer_name
        "invalid_below_minimum_quantity",  # quantity = 0 accepted
    }


def test_every_failure_carries_request_and_response_evidence(tmp_path: Path) -> None:
    report = run_demo(fixed=False, output_dir=tmp_path / "buggy")
    for result in report.results:
        if result.outcome != TestOutcome.FAILED:
            continue
        assert result.evidence is not None, result.name
        assert result.evidence.request is not None, result.name
        assert result.evidence.request.url.startswith("http://127.0.0.1:"), result.name
        assert result.evidence.response is not None, result.name
        assert result.evidence.response.status_code is not None, result.name
        assert result.reason, result.name


def test_fixed_control_api_has_no_failures(tmp_path: Path) -> None:
    report = run_demo(fixed=True, output_dir=tmp_path / "fixed")
    assert report.summary.failed == 0, _failed_names(report)
    assert report.summary.not_run == 0
    assert report.summary.passed == report.summary.total > 0


def test_buggy_and_fixed_runs_generate_the_same_plan_hash(tmp_path: Path) -> None:
    buggy = run_demo(fixed=False, output_dir=tmp_path / "buggy")
    fixed = run_demo(fixed=True, output_dir=tmp_path / "fixed")
    assert buggy.plan_hash == fixed.plan_hash
    assert [result.test_id for result in buggy.results] == [
        result.test_id for result in fixed.results
    ]


def test_demo_writes_markdown_and_json_reports(tmp_path: Path) -> None:
    output_dir = tmp_path / "latest"
    run_demo(fixed=False, output_dir=output_dir)

    markdown = (output_dir / "report.md").read_text(encoding="utf-8")
    assert "# QA Check Report" in markdown
    assert "FAILED" in markdown
    assert "http://127.0.0.1" in markdown

    payload = json.loads((output_dir / "report.json").read_text(encoding="utf-8"))
    assert payload["summary"]["failed"] == 3
    assert payload["spec_title"] == "QA Brick 0 Orders API"
    assert len(payload["plan_hash"]) == 64


def test_no_failure_is_retried(tmp_path: Path) -> None:
    report = run_demo(fixed=False, output_dir=tmp_path / "buggy")
    ids = [result.test_id for result in report.results]
    assert len(ids) == len(set(ids)), "each planned test appears exactly once"
