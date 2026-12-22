"""Temporal worker entry point (Brick 2, Step C).

``qa_platform worker`` polls one task queue with the run-check workflow and
its activities. All durable state lives in Temporal and the platform database,
so this process is disposable: kill it mid-run and the next worker resumes
from history (acceptance G7).
"""

from __future__ import annotations

import asyncio
import sys

from temporalio.client import Client
from temporalio.worker import Worker

from .errors import CheckerError
from .settings import temporal_address, temporal_task_queue
from .temporal_service import connect
from .workflows.activities import ALL_ACTIVITIES
from .workflows.run_check import RunCheckWorkflow


async def run_worker(
    *,
    address: str | None = None,
    client: Client | None = None,
    task_queue: str | None = None,
) -> None:
    """Serve the task queue until the process is interrupted.

    Raises ``CheckerError`` when Temporal is unreachable — callers translate
    that into a distinct exit code instead of a stack trace.
    """
    active = client if client is not None else await connect(address=address)
    if active is None:
        raise CheckerError(
            f"Cannot connect to Temporal at {address or temporal_address()}; "
            "start a dev server first (temporal server start-dev) "
            "or set QA_TEMPORAL_ADDRESS."
        )
    queue = task_queue or temporal_task_queue()
    async with Worker(
        active,
        task_queue=queue,
        workflows=[RunCheckWorkflow],
        activities=ALL_ACTIVITIES,
    ):
        # Block until interrupted; workflow state is durable, so stopping this
        # process only pauses execution until the next worker starts.
        await asyncio.Event().wait()


def serve_worker(*, address: str | None = None, task_queue: str | None = None) -> int:
    """CLI wrapper: run the worker and translate failures into exit codes.

    Returns 0 on a clean stop (Ctrl+C) and 2 when the worker cannot start
    (for example Temporal is not reachable).
    """
    try:
        asyncio.run(run_worker(address=address, task_queue=task_queue))
    except CheckerError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Worker stopped.")
        return 0
    return 0
