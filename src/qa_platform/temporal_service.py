"""Temporal client factory (Brick 2, Step C).

Temporal is never required for Brick 0/1 commands: every entry point treats an
unreachable front end as "durable runs unavailable" (HTTP 503) instead of
crashing. Tests and Docker-free development use the SDK's self-contained
servers (``WorkflowEnvironment.start_time_skipping`` / ``start_local``), which
this module's clients connect to exactly like ``temporal server start-dev``.

Every client is built with ``pydantic_data_converter`` so the typed workflow
contracts (and only those) are what cross the wire.
"""

from __future__ import annotations

import asyncio

from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter

from .settings import temporal_address, temporal_namespace

CONNECT_TIMEOUT_SECONDS = 5.0


async def connect(
    *,
    address: str | None = None,
    namespace: str | None = None,
    timeout: float = CONNECT_TIMEOUT_SECONDS,
) -> Client | None:
    """Connect to Temporal, or return None when it is unreachable.

    Never raises: a missing dev server must degrade to "durable runs off", not
    take down the control API or the worker CLI. The timeout bounds how long a
    caller can hang while the front end is down.
    """
    target = address or temporal_address()
    try:
        return await asyncio.wait_for(
            Client.connect(
                target,
                namespace=namespace or temporal_namespace(),
                data_converter=pydantic_data_converter,
            ),
            timeout=timeout,
        )
    except Exception:  # connection refused, DNS failure, timeout, TLS, ...
        return None
