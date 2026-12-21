from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx

from .models import HttpMethod
from .security import build_local_request_url, ensure_local_base_url
from .spec import SpecDocument

_MAX_SAMPLE_ITEMS = 5
_REQUEST_TIMEOUT_SECONDS = 5.0


@dataclass
class DiscoveryResult:
    samples: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    gaps: list[str] = field(default_factory=list)


def discover_samples(
    spec: SpecDocument,
    base_url: str,
    client: httpx.Client | None = None,
) -> DiscoveryResult:
    """Read a few records from collection endpoints for path-parameter tests."""
    local_base_url = ensure_local_base_url(base_url)
    result = DiscoveryResult()
    owns_client = client is None
    http_client = client or httpx.Client(follow_redirects=False, timeout=_REQUEST_TIMEOUT_SECONDS)

    try:
        for operation in spec.operations:
            if operation.method != HttpMethod.GET or operation.parameters:
                continue
            success_statuses = SpecDocument.success_statuses(operation)
            if not success_statuses:
                continue
            success_status = success_statuses[0]
            schema = operation.response_schemas.get(success_status)
            if not schema or schema.get("type") != "array":
                continue

            url = build_local_request_url(local_base_url, operation.path)
            try:
                response = http_client.request("GET", url, timeout=_REQUEST_TIMEOUT_SECONDS)
            except httpx.HTTPError as exc:
                result.gaps.append(
                    f"Could not read sample data from {operation.display_name}: {exc}"
                )
                continue

            if response.status_code != success_status:
                result.gaps.append(
                    f"Sample discovery for {operation.display_name} expected "
                    f"HTTP {success_status} but got HTTP {response.status_code}."
                )
                continue
            try:
                payload = response.json()
            except ValueError:
                result.gaps.append(
                    f"Sample discovery for {operation.display_name} returned non-JSON data."
                )
                continue
            if not isinstance(payload, list):
                result.gaps.append(
                    f"Sample discovery for {operation.display_name} returned a non-array payload."
                )
                continue

            items = [
                item
                for item in payload[:_MAX_SAMPLE_ITEMS]
                if isinstance(item, dict)
            ]
            if items:
                result.samples[operation.path] = items
    finally:
        if owns_client:
            http_client.close()

    return result


def sample_ids(items: Sequence[dict[str, Any]], parameter_name: str) -> list[str | int]:
    """Find usable identifier values for a path parameter in discovered items."""
    candidates = [parameter_name, "id"]
    if parameter_name.endswith("_id"):
        prefix = parameter_name[: -len("_id")]
        candidates.extend([prefix, f"{prefix}Id"])
    if parameter_name == "id":
        candidates = ["id"]

    values: list[str | int] = []
    seen: set[str] = set()
    for item in items:
        for key in candidates:
            value = item.get(key)
            if isinstance(value, bool):
                continue
            if isinstance(value, int):
                rendered = str(value)
                if rendered not in seen:
                    seen.add(rendered)
                    values.append(value)
            elif isinstance(value, str) and value:
                if value not in seen:
                    seen.add(value)
                    values.append(value)
            if len(values) >= 1:
                return values
    return values
