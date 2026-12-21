from __future__ import annotations

import pytest

from qa_platform.demo_orders_api import create_app
from qa_platform.spec import SpecDocument, SpecError, dereference


def _spec_document() -> SpecDocument:
    return SpecDocument.from_dict(create_app(bug_mode=True).openapi())


def test_parses_every_documented_operation() -> None:
    spec = _spec_document()
    names = {operation.display_name for operation in spec.operations}
    assert names == {
        "GET /health",
        "GET /orders",
        "GET /orders/{order_id}",
        "POST /orders",
    }


def test_spec_hash_is_stable_and_unique() -> None:
    first = _spec_document()
    second = _spec_document()
    assert first.sha256 == second.sha256
    assert len(first.sha256) == 64


def test_order_detail_documents_404_and_success_schema() -> None:
    spec = _spec_document()
    operation = spec.operation("GET", "/orders/{order_id}")
    assert operation is not None
    assert 404 in operation.response_schemas
    assert 200 in operation.response_schemas
    properties = operation.response_schemas[200]["properties"]
    assert "customer_name" in properties
    assert "customer_name" in operation.response_schemas[200]["required"]


def test_create_documents_request_constraints() -> None:
    spec = _spec_document()
    operation = spec.operation("POST", "/orders")
    assert operation is not None
    assert operation.request_schema is not None
    schema = operation.request_schema
    assert sorted(schema["required"]) == ["customer_name", "item", "quantity"]
    assert schema["properties"]["quantity"]["minimum"] == 1
    assert schema["properties"]["quantity"]["type"] == "integer"
    assert 422 in operation.response_schemas
    assert 201 in operation.response_schemas


def test_rejects_non_openapi_documents() -> None:
    with pytest.raises(SpecError, match="OpenAPI 3.x"):
        SpecDocument.from_dict({"swagger": "2.0", "info": {}, "paths": {}})


def test_rejects_documents_without_operations() -> None:
    with pytest.raises(SpecError, match="no supported operations"):
        SpecDocument.from_dict({"openapi": "3.1.0", "info": {}, "paths": {}})


def test_rejects_remote_references() -> None:
    with pytest.raises(SpecError, match="local OpenAPI references"):
        dereference({"$ref": "https://example.test/schema.json"}, {})


def test_dereference_resolves_local_references() -> None:
    root = {"components": {"schemas": {"Thing": {"type": "string"}}}}
    resolved = dereference({"$ref": "#/components/schemas/Thing"}, root)
    assert resolved == {"type": "string"}
