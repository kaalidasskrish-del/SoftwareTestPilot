from __future__ import annotations

from fastapi.testclient import TestClient

from qa_platform.demo_orders_api import create_app


def test_health_endpoint_reports_ok() -> None:
    client = TestClient(create_app(bug_mode=True))
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_list_orders_returns_documented_shape() -> None:
    client = TestClient(create_app(bug_mode=True))
    response = client.get("/orders")
    assert response.status_code == 200
    payload = response.json()
    assert isinstance(payload, list)
    assert payload
    assert {"id", "item", "quantity", "customer_name", "status"} <= set(payload[0])


def test_missing_order_returns_200_in_bug_mode() -> None:
    client = TestClient(create_app(bug_mode=True))
    response = client.get("/orders/999999")
    assert response.status_code == 200
    assert response.json() == {"message": "Order not found"}


def test_missing_order_returns_404_in_fixed_mode() -> None:
    client = TestClient(create_app(bug_mode=False))
    response = client.get("/orders/999999")
    assert response.status_code == 404
    assert response.json() == {"message": "Order not found"}


def test_order_detail_omits_customer_name_in_bug_mode() -> None:
    client = TestClient(create_app(bug_mode=True))
    payload = client.get("/orders/1").json()
    assert "customer_name" not in payload
    assert payload["item"] == "Laptop"


def test_order_detail_includes_customer_name_in_fixed_mode() -> None:
    client = TestClient(create_app(bug_mode=False))
    payload = client.get("/orders/1").json()
    assert payload["customer_name"] == "Ada Lovelace"


def test_create_accepts_zero_quantity_in_bug_mode() -> None:
    client = TestClient(create_app(bug_mode=True))
    response = client.post(
        "/orders",
        json={"item": "Cable", "quantity": 0, "customer_name": "Test User"},
    )
    assert response.status_code == 201
    assert response.json()["quantity"] == 0


def test_create_rejects_zero_quantity_in_fixed_mode() -> None:
    client = TestClient(create_app(bug_mode=False))
    response = client.post(
        "/orders",
        json={"item": "Cable", "quantity": 0, "customer_name": "Test User"},
    )
    assert response.status_code == 422


def test_create_rejects_missing_required_field_in_both_modes() -> None:
    for bug_mode in (True, False):
        client = TestClient(create_app(bug_mode=bug_mode))
        response = client.post("/orders", json={"item": "Cable", "quantity": 1})
        assert response.status_code == 422, bug_mode
        assert response.json()["detail"][0]["type"] == "missing"


def test_openapi_document_is_generated_for_both_modes() -> None:
    for bug_mode in (True, False):
        document = create_app(bug_mode=bug_mode).openapi()
        assert document["openapi"].startswith("3.")
        assert set(document["paths"]) == {
            "/health",
            "/orders",
            "/orders/{order_id}",
        }
