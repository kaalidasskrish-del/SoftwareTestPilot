from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from .models import RunReport, RunSummary, TestOutcome, TestPlan, TestResult
from .plan_hash import compute_plan_hash


def build_report(plan: TestPlan, results: Sequence[TestResult]) -> RunReport:
    passed = sum(1 for result in results if result.outcome == TestOutcome.PASSED)
    failed = sum(1 for result in results if result.outcome == TestOutcome.FAILED)
    not_run = sum(1 for result in results if result.outcome == TestOutcome.NOT_RUN)
    return RunReport(
        title=f"QA Check Report — {plan.spec_title}",
        spec_title=plan.spec_title,
        spec_version=plan.spec_version,
        spec_sha256=plan.spec_sha256,
        plan_hash=compute_plan_hash(plan),
        base_url=plan.base_url,
        summary=RunSummary(
            total=len(results),
            passed=passed,
            failed=failed,
            not_run=not_run,
        ),
        results=list(results),
        gaps=list(plan.gaps),
    )


def render_markdown(report: RunReport) -> str:
    summary = report.summary
    lines = [
        f"# {report.title}",
        "",
        f"- Generated: {report.generated_at.isoformat()}",
        f"- Target: `{report.base_url}`",
        f"- Spec: `{report.spec_title}` v{report.spec_version}",
        f"- Spec SHA-256: `{report.spec_sha256}`",
        f"- Plan SHA-256: `{report.plan_hash}`",
        "",
        "## Summary",
        "",
        "| Status | Count |",
        "|---|---:|",
        f"| PASSED | {summary.passed} |",
        f"| FAILED | {summary.failed} |",
        f"| NOT RUN | {summary.not_run} |",
        f"| **Total** | **{summary.total}** |",
        "",
        "## Results",
        "",
    ]

    for index, result in enumerate(report.results, start=1):
        lines.extend(_render_result(index, result))

    if report.gaps:
        lines.extend(["## Coverage notes", ""])
        for gap in report.gaps:
            lines.append(f"- {gap}")
        lines.append("")

    lines.extend(
        [
            "## Interpretation",
            "",
            "- PASSED: the observed response matched the documented expectation.",
            "- FAILED: the API behavior violated the documented contract.",
            "- NOT RUN: no verdict was made; a reason is provided for each item.",
            "",
            "AI-generated explanations are not part of this deterministic report.",
        ]
    )
    return "\n".join(lines) + "\n"


def write_report(report: RunReport, output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    markdown_path = output_dir / "report.md"
    json_path = output_dir / "report.json"

    markdown_path.write_text(render_markdown(report), encoding="utf-8")
    json_path.write_text(
        json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return markdown_path, json_path


def _render_result(index: int, result: TestResult) -> list[str]:
    lines = [
        f"### {index}. {result.name}",
        "",
        f"- Check: `{result.check}`",
        f"- Operation: `{result.operation}`",
        f"- Risk: `{result.risk.value}`",
        f"- Outcome: **{result.outcome.value.upper()}**",
        f"- Expected: {result.expected}",
        f"- Actual: {result.actual}",
    ]
    if result.reason:
        lines.append(f"- Reason: {result.reason}")

    if result.evidence and result.evidence.request:
        request = result.evidence.request
        lines.append(f"- Request: `{request.method.value} {request.url}`")
        if request.json_body is not None:
            lines.append(
                f"- Request body: `{json.dumps(request.json_body, ensure_ascii=False, sort_keys=True)}`"
            )

    if result.evidence and result.evidence.response:
        response = result.evidence.response
        if response.error:
            lines.append(f"- Response error: `{response.error}`")
        else:
            lines.append(f"- Response: HTTP {response.status_code}")
            if response.content_type:
                lines.append(f"- Response content type: `{response.content_type}`")
            if response.elapsed_ms is not None:
                lines.append(f"- Duration: {response.elapsed_ms:.1f} ms")
            if response.body is not None:
                body_text = (
                    response.body
                    if isinstance(response.body, str)
                    else json.dumps(response.body, ensure_ascii=False, sort_keys=True)
                )
                lines.append(f"- Response body: `{body_text}`")
    else:
        lines.append("- Evidence: no request was executed")

    lines.append("")
    return lines
