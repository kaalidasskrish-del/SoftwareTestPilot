from __future__ import annotations

from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

ORDER_SEED: list[dict[str, Any]] = [
    {
        "id": 1,
        "item": "Laptop",
        "quantity": 1,
        "customer_name": "Ada Lovelace",
        "status": "created",
    },
    {
        "id": 2,
        "item": "Keyboard",
        "quantity": 2,
        "customer_name": "Grace Hopper",
        "status": "shipped",
    },
    {
        "id": 3,
        "item": "Mouse",
        "quantity": 1,
        "customer_name": "Alan Turing",
        "status": "created",
    },
]

_ORDER_FIELDS = {"item", "quantity", "customer_name"}


class ErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str


class Order(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    item: str = Field(min_length=1)
    quantity: int = Field(ge=1)
    customer_name: str = Field(min_length=1)
    status: Literal["created", "shipped"] = "created"


class OrderCreate(BaseModel):
    """Documentation-only request model.

    The demo endpoint performs its own validation so the planted
    `quantity >= 1` bug can exist while the OpenAPI contract still documents
    the constraint.
    """

    model_config = ConfigDict(extra="forbid")

    item: str = Field(min_length=1)
    quantity: int = Field(ge=1)
    customer_name: str = Field(min_length=1)


_VALIDATION_ERROR_SCHEMA = {
    "type": "object",
    "required": ["detail"],
    "properties": {
        "detail": {
            "type": "array",
            "items": {"type": "object"},
        }
    },
}


def _validation_error(errors: list[dict[str, Any]]) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": errors})


async def _read_and_validate_order(request: Request, *, bug_mode: bool) -> dict[str, Any] | JSONResponse:
    try:
        data = await request.json()
    except Exception:
        return _validation_error(
            [
                {
                    "loc": ["body"],
                    "msg": "Invalid JSON body",
                    "type": "value_error.json",
                }
            ]
        )

    if not isinstance(data, dict):
        return _validation_error(
            [
                {
                    "loc": ["body"],
                    "msg": "Request body must be a JSON object",
                    "type": "model_attributes_type",
                }
            ]
        )

    errors: list[dict[str, Any]] = []
    unexpected = sorted(set(data) - _ORDER_FIELDS)
    if unexpected:
        errors.append(
            {
                "loc": ["body"],
                "msg": f"Unexpected fields: {', '.join(unexpected)}",
                "type": "extra_forbidden",
            }
        )

    if "item" not in data:
        errors.append({"loc": ["body", "item"], "msg": "Field required", "type": "missing"})
    elif not isinstance(data["item"], str) or not data["item"].strip():
        errors.append(
            {"loc": ["body", "item"], "msg": "String should not be empty", "type": "string_too_short"}
        )

    if "quantity" not in data:
        errors.append({"loc": ["body", "quantity"], "msg": "Field required", "type": "missing"})
    elif isinstance(data["quantity"], bool) or not isinstance(data["quantity"], int):
        errors.append(
            {"loc": ["body", "quantity"], "msg": "Input should be an integer", "type": "int_parsing"}
        )
    elif not bug_mode and data["quantity"] < 1:
        errors.append(
            {
                "loc": ["body", "quantity"],
                "msg": "Input should be greater than or equal to 1",
                "type": "greater_than_equal",
            }
        )

    if "customer_name" not in data:
        errors.append(
            {"loc": ["body", "customer_name"], "msg": "Field required", "type": "missing"}
        )
    elif not isinstance(data["customer_name"], str) or not data["customer_name"].strip():
        errors.append(
            {
                "loc": ["body", "customer_name"],
                "msg": "String should not be empty",
                "type": "string_too_short",
            }
        )

    if errors:
        return _validation_error(errors)

    return {
        "item": str(data["item"]).strip(),
        "quantity": int(data["quantity"]),
        "customer_name": str(data["customer_name"]).strip(),
    }


def create_app(*, bug_mode: bool = True) -> FastAPI:
    """Create the Orders API.

    `bug_mode=True` seeds the three intentional defects used by Brick 0.
    `bug_mode=False` provides the fixed control used to prove the checker is fair.
    """
    orders = [dict(order) for order in ORDER_SEED]
    state = {"next_id": len(orders) + 1}

    app = FastAPI(
        title="QA Brick 0 Orders API",
        version="1.0.0",
        description="Local sample API with three deliberate bugs in bug_mode.",
    )

    @app.get("/health", tags=["meta"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/orders", response_model=list[Order], tags=["orders"])
    def list_orders() -> list[dict[str, Any]]:
        return orders

    @app.get(
        "/orders/{order_id}",
        response_model=Order,
        responses={
            404: {
                "description": "Order not found",
                "content": {
                    "application/json": {
                        "schema": ErrorResponse.model_json_schema(),
                    }
                },
            }
        },
        tags=["orders"],
    )
    def get_order(order_id: int) -> JSONResponse:
        order = next((item for item in orders if item["id"] == order_id), None)
        if order is None:
            if bug_mode:
                # Bug 1: returns HTTP 200 for a missing order.
                return JSONResponse(
                    status_code=200,
                    content={"message": "Order not found"},
                )
            return JSONResponse(
                status_code=404,
                content=ErrorResponse(message="Order not found").model_dump(),
            )

        if bug_mode:
            # Bug 2: omits the required customer_name field.
            return JSONResponse(
                status_code=200,
                content={key: value for key, value in order.items() if key != "customer_name"},
            )
        return JSONResponse(status_code=200, content=order)

    @app.post(
        "/orders",
        response_model=Order,
        status_code=201,
        responses={
            422: {
                "description": "Validation error",
                "content": {
                    "application/json": {
                        "schema": _VALIDATION_ERROR_SCHEMA,
                    }
                },
            }
        },
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": OrderCreate.model_json_schema(),
                    }
                },
            }
        },
        tags=["orders"],
    )
    async def create_order(request: Request) -> JSONResponse:
        payload = await _read_and_validate_order(request, bug_mode=bug_mode)
        if isinstance(payload, JSONResponse):
            return payload

        order_id = state["next_id"]
        state["next_id"] += 1
        created = {
            "id": order_id,
            **payload,
            "status": "created",
        }
        orders.append(created)
        return JSONResponse(status_code=201, content=created)

    return app


app = create_app(bug_mode=True)
