"""Temporal settings, unreachable-front-end degradation, worker CLI (Step C).

Brick 0/1 must never require Temporal: an unreachable front end degrades to
"durable runs off" (``connect`` returns None, the worker CLI exits 2) instead
of crashing or hanging.
"""

from __future__ import annotations

import asyncio

import pytest

from qa_platform import temporal_service
from qa_platform.cli import build_parser, main
from qa_platform.settings import temporal_address, temporal_namespace, temporal_task_queue
from qa_platform.worker import serve_worker

_UNREACHABLE = "127.0.0.1:1"


def test_temporal_settings_default_to_the_docker_free_dev_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("QA_TEMPORAL_ADDRESS", raising=False)
    monkeypatch.delenv("QA_TEMPORAL_NAMESPACE", raising=False)
    monkeypatch.delenv("QA_TEMPORAL_TASK_QUEUE", raising=False)

    assert temporal_address() == "127.0.0.1:7233"
    assert temporal_namespace() == "default"
    assert temporal_task_queue() == "qa-platform"


def test_temporal_settings_read_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QA_TEMPORAL_ADDRESS", "temporal.example:7233")
    monkeypatch.setenv("QA_TEMPORAL_NAMESPACE", "team-qa")
    monkeypatch.setenv("QA_TEMPORAL_TASK_QUEUE", "qa-team")

    assert temporal_address() == "temporal.example:7233"
    assert temporal_namespace() == "team-qa"
    assert temporal_task_queue() == "qa-team"


def test_connect_returns_none_when_the_front_end_is_unreachable() -> None:
    client = asyncio.run(temporal_service.connect(address=_UNREACHABLE, timeout=3.0))
    assert client is None, "an unreachable Temporal must degrade, not raise"


def test_worker_cli_exits_2_when_temporal_is_unreachable(capsys: pytest.CaptureFixture) -> None:
    code = serve_worker(address=_UNREACHABLE, task_queue="test-queue")

    assert code == 2
    captured = capsys.readouterr()
    assert "ERROR" in captured.err
    assert _UNREACHABLE in captured.err


def test_worker_subcommand_is_wired_into_the_cli() -> None:
    args = build_parser().parse_args(
        ["worker", "--address", "host.example:7233", "--task-queue", "qa-x"]
    )
    assert args.command == "worker"
    assert args.address == "host.example:7233"
    assert args.task_queue == "qa-x"

    # The dispatch path itself: unreachable address → exit code 2, no traceback.
    assert main(["worker", "--address", _UNREACHABLE]) == 2
