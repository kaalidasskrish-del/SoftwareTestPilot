from __future__ import annotations

from pathlib import Path

import pytest

from qa_platform.cli import main


def test_demo_command_fails_the_run_when_bugs_are_found(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["demo", "--output", str(tmp_path / "buggy")])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "buggy sample" in captured.out
    assert "3 failed" in captured.out
    assert "FAILED:" in captured.out
    assert (tmp_path / "buggy" / "report.md").exists()
    assert (tmp_path / "buggy" / "report.json").exists()


def test_fixed_demo_command_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["demo", "--fixed", "--output", str(tmp_path / "fixed")])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "bug-free control" in captured.out
    assert "0 failed" in captured.out
    assert "FAILED:" not in captured.out


def test_check_command_rejects_non_local_targets(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = main(["check", "--base-url", "http://example.com"])
    captured = capsys.readouterr()
    assert exit_code == 2
    assert "ERROR:" in captured.err
    assert "localhost" in captured.err


def test_check_command_reports_a_stopped_local_target(capsys: pytest.CaptureFixture[str]) -> None:
    # Port 1 on localhost is not a usable API: the run must fail loudly
    # instead of reporting a green result.
    exit_code = main(["check", "--base-url", "http://127.0.0.1:1"])
    captured = capsys.readouterr()
    assert exit_code == 2
    assert "ERROR:" in captured.err


def test_help_lists_both_commands(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--help"])
    assert excinfo.value.code == 0
    captured = capsys.readouterr()
    assert "demo" in captured.out
    assert "check" in captured.out
