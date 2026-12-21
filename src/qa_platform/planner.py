from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import Any

from .discovery import sample_ids
from .models import (
    ApiRequest,
    HttpMethod,
    RiskLevel,
    TestCase,
    TestPlan,
)
from .policy import classify_request
from .spec import Operation, SpecDocument

_MAX_VALID_VALUE_DEPTH = 6


def plan_spec(
    spec: SpecDocument,
    base_url: str,
    samples: Mapping[str, Sequence[dict[str, Any]]] | None = None,
    discovery_gaps: Sequence[str] | None = None,
) -> TestPlan:
    """Create deterministic tests from an OpenAPI document.

    This function is intentionally free of LLM calls. It derives checks from the
    documented contract only; it never reads planted-bug information.
    """
    samples_by_path = {path: list(items) for path, items in (samples or {}).items()}
    cases: list[TestCase] = []
    gaps: list[str] = []
    used_ids: set[str] = set()

    for operation in spec.operations:
        if operation.method == HttpMethod.GET:
            _plan_get_operation(operation, samples_by_path, cases, gaps, used_ids)
        elif operation.method in {HttpMethod.POST, HttpMethod.PUT, HttpMethod.PATCH}:
            _plan_request_operation(operation, cases, gaps, used_ids)
        else:
            cases.append(
                _not_run_case(
                    operation,
                    check="unsupported_method",
                    name=f"{operation.display_name} — unsupported method",
                    description="The checker does not generate tests for this HTTP method yet.",
                    reason=f"Unsupported method {operation.method} for this brick.",
                    used_ids=used_ids,
                )
            )
            gaps.append(f"{operation.display_name}: method {operation.method} not supported yet.")

    for gap in (discovery_gaps or []):
        if gap not in gaps:
            gaps.append(gap)

    return TestPlan(
        spec_title=spec.title,
        spec_version=spec.version,
        spec_sha256=spec.sha256,
        base_url=base_url,
        cases=cases,
        gaps=gaps,
    )


def _plan_get_operation(
    operation: Operation,
    samples: Mapping[str, list[dict[str, Any]]],
    cases: list[TestCase],
    gaps: list[str],
    used_ids: set[str],
) -> None:
    success_status = _preferred_success_status(operation)
    if success_status is None:
        cases.append(
            _not_run_case(
                operation,
                check="no_documented_success_response",
                name=f"{operation.display_name} — no documented success response",
                description="A valid-response test requires a documented 2xx response.",
                reason="No documented 2xx response in the OpenAPI specification.",
                used_ids=used_ids,
            )
        )
        gaps.append(f"{operation.display_name}: no documented 2xx response.")
        return

    non_path_required = [
        parameter
        for parameter in operation.required_parameters
        if parameter.location != "path"
    ]
    if non_path_required:
        names = ", ".join(parameter.name for parameter in non_path_required)
        cases.append(
            _not_run_case(
                operation,
                check="unsupported_required_parameters",
                name=f"{operation.display_name} — unsupported required parameters",
                description="Required non-path parameters are not supported in this brick yet.",
                reason=f"Required parameters are not supported yet: {names}.",
                used_ids=used_ids,
            )
        )
        gaps.append(f"{operation.display_name}: required parameters not supported yet: {names}.")
        return

    path_parameters = operation.path_parameters
    if not path_parameters:
        cases.append(
            TestCase(
                id=_unique_case_id(operation, "valid_request", used_ids),
                name=f"{operation.display_name} — valid request returns documented response",
                operation=operation.display_name,
                check="valid_response",
                description="A valid request must return the documented success status and response schema.",
                request=ApiRequest(method=operation.method, path=operation.path),
                expected_status=success_status,
                expected_response_schema=operation.response_schemas.get(success_status),
                risk=classify_request(operation.method, operation.path).risk,
            )
        )
        return

    if len(path_parameters) != 1:
        cases.append(
            _not_run_case(
                operation,
                check="unsupported_path_parameters",
                name=f"{operation.display_name} — unsupported path parameters",
                description="Only single path-parameter lookups are supported in this brick yet.",
                reason="More than one path parameter is not supported yet.",
                used_ids=used_ids,
            )
        )
        gaps.append(f"{operation.display_name}: multiple path parameters not supported yet.")
        return

    parameter = path_parameters[0]
    parameter_type = parameter.schema.get("type")
    if parameter_type not in {"integer", "string"}:
        cases.append(
            _not_run_case(
                operation,
                check="unsupported_path_parameter_type",
                name=f"{operation.display_name} — unsupported path parameter type",
                description="Path parameter lookup tests support integer and string IDs only.",
                reason=f"Unsupported path parameter type: {parameter_type!r}.",
                used_ids=used_ids,
            )
        )
        gaps.append(f"{operation.display_name}: unsupported path parameter type {parameter_type!r}.")
        return

    collection_path = operation.path.split("{", 1)[0].rstrip("/") or "/"
    items = samples.get(collection_path, [])
    id_values = sample_ids(items, parameter.name)

    if not id_values:
        cases.append(
            _not_run_case(
                operation,
                check="valid_lookup",
                name=f"{operation.display_name} — existing record returns documented response",
                description="A valid lookup requires a sample record with a usable identifier.",
                reason=f"No sample record with a usable {parameter.name} value was available.",
                used_ids=used_ids,
            )
        )
        cases.append(
            _not_run_case(
                operation,
                check="documented_not_found",
                name=f"{operation.display_name} — missing record returns documented 404",
                description="A missing-record test requires a sample record to derive a safe unknown ID.",
                reason=f"No sample record with a usable {parameter.name} value was available.",
                used_ids=used_ids,
            )
        )
        gaps.append(
            f"{operation.display_name}: no sample data available for {parameter.name} lookups."
        )
        return

    valid_value = id_values[0]
    cases.append(
        TestCase(
            id=_unique_case_id(operation, "valid_lookup", used_ids),
            name=f"{operation.display_name} — existing record returns documented response",
            operation=operation.display_name,
            check="valid_lookup",
            description="An existing record must return the documented success status and response schema.",
            request=ApiRequest(
                method=operation.method,
                path=operation.path,
                path_params={parameter.name: valid_value},
            ),
            expected_status=success_status,
            expected_response_schema=operation.response_schemas.get(success_status),
            risk=classify_request(operation.method, operation.path).risk,
        )
    )

    if 404 not in operation.response_schemas:
        gaps.append(f"{operation.display_name}: no documented 404 response for missing records.")
        return

    unknown_value = _unknown_id_value(id_values, parameter_type)
    if unknown_value is None:
        cases.append(
            _not_run_case(
                operation,
                check="documented_not_found",
                name=f"{operation.display_name} — missing record returns documented 404",
                description="A safe unknown ID could not be derived from the sample data.",
                reason=f"Could not derive a safe unknown value for path parameter {parameter.name}.",
                used_ids=used_ids,
            )
        )
        return

    cases.append(
        TestCase(
            id=_unique_case_id(operation, "documented_not_found", used_ids),
            name=f"{operation.display_name} — missing record returns documented 404",
            operation=operation.display_name,
            check="documented_not_found",
            description="A request for a non-existent record must return the documented 404 status.",
            request=ApiRequest(
                method=operation.method,
                path=operation.path,
                path_params={parameter.name: unknown_value},
            ),
            expected_status=404,
            expected_response_schema=None,
            risk=classify_request(operation.method, operation.path).risk,
        )
    )


def _plan_request_operation(
    operation: Operation,
    cases: list[TestCase],
    gaps: list[str],
    used_ids: set[str],
) -> None:
    success_status = _preferred_success_status(operation)
    if success_status is None:
        cases.append(
            _not_run_case(
                operation,
                check="no_documented_success_response",
                name=f"{operation.display_name} — no documented success response",
                description="A valid-request test requires a documented 2xx response.",
                reason="No documented 2xx response in the OpenAPI specification.",
                used_ids=used_ids,
            )
        )
        gaps.append(f"{operation.display_name}: no documented 2xx response.")
        return

    if operation.path_parameters:
        cases.append(
            _not_run_case(
                operation,
                check="unsupported_path_parameters",
                name=f"{operation.display_name} — unsupported path parameters",
                description="Request-body tests with path parameters are not supported yet.",
                reason="Path parameters in write operations are not supported yet.",
                used_ids=used_ids,
            )
        )
        gaps.append(f"{operation.display_name}: write operations with path parameters not supported yet.")
        return

    non_body_required = [
        parameter
        for parameter in operation.required_parameters
        if parameter.location in {"query", "header", "cookie"}
    ]
    if non_body_required:
        names = ", ".join(parameter.name for parameter in non_body_required)
        cases.append(
            _not_run_case(
                operation,
                check="unsupported_required_parameters",
                name=f"{operation.display_name} — unsupported required parameters",
                description="Required query/header/cookie parameters are not supported yet.",
                reason=f"Required parameters are not supported yet: {names}.",
                used_ids=used_ids,
            )
        )
        gaps.append(f"{operation.display_name}: required parameters not supported yet: {names}.")
        return

    request_schema = operation.request_schema
    if request_schema is None:
        cases.append(
            _not_run_case(
                operation,
                check="unsupported_request_body",
                name=f"{operation.display_name} — unsupported request body",
                description="A JSON object request body is required to generate request tests.",
                reason="No application/json request body schema in the specification.",
                used_ids=used_ids,
            )
        )
        gaps.append(f"{operation.display_name}: no JSON request body schema.")
        return

    if request_schema.get("type") != "object":
        cases.append(
            _not_run_case(
                operation,
                check="unsupported_request_schema",
                name=f"{operation.display_name} — unsupported request schema",
                description="Only JSON object request bodies are supported in this brick.",
                reason=f"Unsupported request schema type: {request_schema.get('type')!r}.",
                used_ids=used_ids,
            )
        )
        gaps.append(f"{operation.display_name}: unsupported request schema type.")
        return

    valid_body = _build_valid_value(request_schema, depth=0)
    if not isinstance(valid_body, dict):
        cases.append(
            _not_run_case(
                operation,
                check="valid_request",
                name=f"{operation.display_name} — valid request returns documented response",
                description="A safe valid request body could not be derived from the schema.",
                reason="Could not derive a valid request body from the documented schema.",
                used_ids=used_ids,
            )
        )
        gaps.append(f"{operation.display_name}: could not derive a valid request body.")
        return

    cases.append(
        TestCase(
            id=_unique_case_id(operation, "valid_request", used_ids),
            name=f"{operation.display_name} — valid request returns documented response",
            operation=operation.display_name,
            check="valid_request",
            description="A valid request must return the documented success status and response schema.",
            request=ApiRequest(
                method=operation.method,
                path=operation.path,
                json_body=valid_body,
            ),
            expected_status=success_status,
            expected_response_schema=operation.response_schemas.get(success_status),
            risk=classify_request(operation.method, operation.path).risk,
        )
    )

    validation_status = 422 if 422 in operation.response_schemas else None
    if validation_status is None:
        gaps.append(f"{operation.display_name}: no documented 422 response for invalid input.")
        return

    for check, description, body in _boundary_variations(request_schema):
        cases.append(
            TestCase(
                id=_unique_case_id(operation, check, used_ids),
                name=f"{operation.display_name} — {description}",
                operation=operation.display_name,
                check=check,
                description=f"Invalid input must be rejected with HTTP {validation_status}.",
                request=ApiRequest(
                    method=operation.method,
                    path=operation.path,
                    json_body=body,
                ),
                expected_status=validation_status,
                expected_response_schema=None,
                risk=classify_request(operation.method, operation.path).risk,
            )
        )


def _preferred_success_status(operation: Operation) -> int | None:
    statuses = SpecDocument.success_statuses(operation)
    for preferred in (200, 201, 202, 204):
        if preferred in statuses:
            return preferred
    return statuses[0] if statuses else None


def _unknown_id_value(
    id_values: Sequence[str | int],
    parameter_type: str,
) -> str | int | None:
    if parameter_type == "integer":
        integers = [value for value in id_values if isinstance(value, int)]
        if not integers:
            return None
        return max(integers) + 1_000_000
    if parameter_type == "string":
        if not id_values:
            return None
        candidate = "__qa_missing_record__"
        if all(candidate != str(value) for value in id_values):
            return candidate
        return f"{candidate}_2"
    return None


def _build_valid_value(schema: dict[str, Any], depth: int = 0) -> Any:
    if depth > _MAX_VALID_VALUE_DEPTH:
        return None
    schema_type = schema.get("type")
    enum_values = schema.get("enum")
    if isinstance(enum_values, list) and enum_values:
        return enum_values[0]

    if schema_type == "object":
        properties = schema.get("properties")
        if not isinstance(properties, dict):
            return {}
        required = schema.get("required")
        required_names = [name for name in required if isinstance(name, str)] if isinstance(required, list) else []
        result: dict[str, Any] = {}
        for name in required_names:
            property_schema = properties.get(name)
            if not isinstance(property_schema, dict):
                return None
            value = _build_valid_value(property_schema, depth + 1)
            if value is None:
                return None
            result[name] = value
        return result
    if schema_type == "string":
        if schema.get("format") == "email":
            return "sample@example.test"
        minimum_length = schema.get("minLength")
        if isinstance(minimum_length, int) and minimum_length > 0:
            return "a" * minimum_length
        return "sample"
    if schema_type == "integer":
        minimum = schema.get("minimum")
        if isinstance(minimum, (int, float)) and not isinstance(minimum, bool):
            return int(minimum)
        return 1
    if schema_type == "number":
        minimum = schema.get("minimum")
        if isinstance(minimum, (int, float)) and not isinstance(minimum, bool):
            return float(minimum)
        return 1.0
    if schema_type == "boolean":
        return True
    if schema_type == "array":
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            item = _build_valid_value(item_schema, depth + 1)
            if item is None:
                return None
            return [item]
        return []
    return None


def _boundary_variations(schema: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    variations: list[tuple[str, str, dict[str, Any]]] = []
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return variations

    required = schema.get("required")
    required_names = [name for name in required if isinstance(name, str)] if isinstance(required, list) else []

    for property_name in sorted(properties.keys()):
        property_schema = properties.get(property_name)
        if not isinstance(property_schema, dict):
            continue
        property_type = property_schema.get("type")

        if property_type in {"integer", "number"}:
            minimum = property_schema.get("minimum")
            if isinstance(minimum, (int, float)) and not isinstance(minimum, bool):
                invalid_value = minimum - 1
                if property_type == "integer":
                    invalid_value = int(invalid_value)
                variations.append(
                    (
                        f"invalid_below_minimum_{property_name}",
                        f"{property_name} below documented minimum {_format_number(minimum)}",
                        _replace_property(schema, property_name, invalid_value),
                    )
                )
        elif property_type == "string":
            minimum_length = property_schema.get("minLength")
            if isinstance(minimum_length, int) and minimum_length > 0:
                variations.append(
                    (
                        f"invalid_below_min_length_{property_name}",
                        f"{property_name} below documented minLength {minimum_length}",
                        _replace_property(schema, property_name, ""),
                    )
                )

    for missing_property in sorted(required_names):
        missing_body = deepcopy(_build_valid_value(schema, depth=0) or {})
        missing_body.pop(missing_property, None)
        variations.append(
            (
                f"missing_required_{missing_property}",
                f"missing required field {missing_property}",
                missing_body,
            )
        )

    return variations


def _replace_property(schema: dict[str, Any], property_name: str, value: Any) -> dict[str, Any]:
    body = _build_valid_value(schema, depth=0)
    if not isinstance(body, dict):
        return {}
    body[property_name] = value
    return body


def _format_number(value: int | float) -> str:
    """Render whole numbers without a trailing `.0` in report text."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:80] or "case"


def _unique_case_id(operation: Operation, check: str, used_ids: set[str]) -> str:
    base = f"{_slug(operation.method)}-{_slug(operation.path)}-{_slug(check)}"
    candidate = base
    suffix = 2
    while candidate in used_ids:
        candidate = f"{base}-{suffix}"
        suffix += 1
    used_ids.add(candidate)
    return candidate


def _not_run_case(
    operation: Operation,
    *,
    check: str,
    name: str,
    description: str,
    reason: str,
    used_ids: set[str],
) -> TestCase:
    return TestCase(
        id=_unique_case_id(operation, check, used_ids),
        name=name,
        operation=operation.display_name,
        check=check,
        description=description,
        request=None,
        expected_status=None,
        expected_response_schema=None,
        risk=RiskLevel.L0_READ_ONLY,
        not_run_reason=reason,
    )
