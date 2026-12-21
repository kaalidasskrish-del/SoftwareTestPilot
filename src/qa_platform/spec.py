from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from .models import HttpMethod

_HTTP_METHODS = ("get", "post", "put", "patch", "delete")
_SUCCESS_STATUSES = tuple(range(200, 300))


class SpecError(ValueError):
    """Raised when an OpenAPI document cannot be used safely."""


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def _resolve_pointer(document: dict[str, Any], ref: str) -> Any:
    if not ref.startswith("#/"):
        raise SpecError(f"Only local OpenAPI references are supported: {ref}")
    node: Any = document
    for raw_part in ref[2:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        try:
            node = node[part]
        except (KeyError, TypeError) as exc:
            raise SpecError(f"OpenAPI reference cannot be resolved: {ref}") from exc
    return node


def dereference(node: Any, root: dict[str, Any], seen: frozenset[str] = frozenset()) -> Any:
    """Replace local $ref values with their referenced values (cycle-safe)."""
    if isinstance(node, list):
        return [dereference(item, root, seen) for item in node]
    if not isinstance(node, dict):
        return node

    ref = node.get("$ref")
    if isinstance(ref, str):
        if ref in seen:
            # A recursive schema cannot be fully inlined; keep a permissive object
            # shape so the planner can treat it as unsupported rather than crash.
            return {"type": "object"}
        resolved = _resolve_pointer(root, ref)
        siblings = {key: value for key, value in node.items() if key != "$ref"}
        merged = dict(resolved)
        merged.update(siblings)
        return dereference(merged, root, seen | {ref})

    return {key: dereference(value, root, seen) for key, value in node.items()}


@dataclass(frozen=True)
class Parameter:
    name: str
    location: str
    required: bool
    schema: dict[str, Any]


@dataclass(frozen=True)
class Operation:
    method: HttpMethod
    path: str
    operation_id: str
    parameters: tuple[Parameter, ...]
    request_schema: dict[str, Any] | None
    response_schemas: dict[int, dict[str, Any]]

    @property
    def display_name(self) -> str:
        return f"{self.method.value} {self.path}"

    @property
    def path_parameters(self) -> tuple[Parameter, ...]:
        return tuple(parameter for parameter in self.parameters if parameter.location == "path")

    @property
    def required_parameters(self) -> tuple[Parameter, ...]:
        return tuple(parameter for parameter in self.parameters if parameter.required)


@dataclass(frozen=True)
class SpecDocument:
    raw: dict[str, Any]
    title: str
    version: str
    sha256: str
    operations: tuple[Operation, ...]

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> SpecDocument:
        if not isinstance(raw, dict):
            raise SpecError("OpenAPI document must be a JSON object.")
        openapi_version = str(raw.get("openapi", ""))
        if not openapi_version.startswith("3."):
            raise SpecError(f"Only OpenAPI 3.x documents are supported, got: {openapi_version!r}")

        info = raw.get("info") or {}
        title = str(info.get("title") or "Untitled API")
        version = str(info.get("version") or "0.0.0")
        sha256 = hashlib.sha256(_canonical_json(raw).encode("utf-8")).hexdigest()

        operations: list[Operation] = []
        paths = raw.get("paths")
        if not isinstance(paths, dict):
            raise SpecError("OpenAPI document has no paths object.")

        for path in sorted(paths.keys()):
            path_item = paths[path]
            if not isinstance(path_item, dict):
                continue
            path_level_parameters = path_item.get("parameters") or []

            for method in _HTTP_METHODS:
                operation_raw = path_item.get(method)
                if not isinstance(operation_raw, dict):
                    continue
                operation_level_parameters = operation_raw.get("parameters") or []
                parameters = _collect_parameters(
                    path_level_parameters + operation_level_parameters,
                    raw,
                )
                request_schema = _request_schema(operation_raw, raw)
                response_schemas = _response_schemas(operation_raw, raw)
                operation_id = str(
                    operation_raw.get("operationId")
                    or f"{method}_{path.strip('/').replace('/', '_') or 'root'}"
                )
                operations.append(
                    Operation(
                        method=HttpMethod(method.upper()),
                        path=str(path),
                        operation_id=operation_id,
                        parameters=parameters,
                        request_schema=request_schema,
                        response_schemas=response_schemas,
                    )
                )

        if not operations:
            raise SpecError("OpenAPI document contains no supported operations.")

        return cls(
            raw=raw,
            title=title,
            version=version,
            sha256=sha256,
            operations=tuple(operations),
        )

    def operation(self, method: str, path: str) -> Operation | None:
        target = HttpMethod(method.upper())
        for operation in self.operations:
            if operation.method == target and operation.path == path:
                return operation
        return None

    def response_schema(self, operation: Operation, status: int) -> dict[str, Any] | None:
        return operation.response_schemas.get(status)

    @staticmethod
    def success_statuses(operation: Operation) -> tuple[int, ...]:
        return tuple(
            status
            for status in sorted(operation.response_schemas)
            if status in _SUCCESS_STATUSES
        )


def _collect_parameters(raw_parameters: list[Any], root: dict[str, Any]) -> tuple[Parameter, ...]:
    collected: dict[tuple[str, str], Parameter] = {}
    for raw_parameter in raw_parameters:
        if not isinstance(raw_parameter, dict):
            continue
        parameter = dereference(raw_parameter, root)
        name = parameter.get("name")
        location = parameter.get("in")
        if not isinstance(name, str) or not isinstance(location, str):
            continue
        schema = parameter.get("schema") or {"type": "string"}
        collected[(name, location)] = Parameter(
            name=name,
            location=location,
            required=bool(parameter.get("required", location == "path")),
            schema=dereference(schema, root),
        )
    return tuple(collected[key] for key in sorted(collected))


def _request_schema(operation_raw: dict[str, Any], root: dict[str, Any]) -> dict[str, Any] | None:
    request_body = dereference(operation_raw.get("requestBody"), root)
    if not isinstance(request_body, dict):
        return None
    content = request_body.get("content")
    if not isinstance(content, dict):
        return None
    json_content = content.get("application/json")
    if not isinstance(json_content, dict):
        return None
    schema = json_content.get("schema")
    if not isinstance(schema, dict):
        return None
    resolved = dereference(schema, root)
    if not isinstance(resolved, dict):
        return None
    return resolved


def _response_schemas(operation_raw: dict[str, Any], root: dict[str, Any]) -> dict[int, dict[str, Any]]:
    responses = operation_raw.get("responses")
    if not isinstance(responses, dict):
        return {}
    collected: dict[int, dict[str, Any]] = {}
    for status_raw, raw_response in responses.items():
        status = str(status_raw)
        if not status.isdigit():
            continue
        response = dereference(raw_response, root)
        if not isinstance(response, dict):
            continue
        content = response.get("content")
        if not isinstance(content, dict):
            continue
        json_content = content.get("application/json")
        if not isinstance(json_content, dict):
            continue
        schema = json_content.get("schema")
        if not isinstance(schema, dict):
            continue
        collected[int(status)] = dereference(schema, root)
    return collected
