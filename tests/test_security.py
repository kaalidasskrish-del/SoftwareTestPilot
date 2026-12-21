from __future__ import annotations

import pytest

from qa_platform.errors import CheckerError
from qa_platform.security import build_local_request_url, ensure_local_base_url


@pytest.mark.parametrize(
    "base_url",
    [
        "http://example.com",
        "https://api.example.com/v1",
        "ftp://127.0.0.1",
        "http://user:pass@127.0.0.1:8000",
        "http://127.0.0.1:8000?debug=true",
        "",
        "not-a-url",
    ],
)
def test_rejects_non_local_or_unsafe_targets(base_url: str) -> None:
    with pytest.raises(CheckerError):
        ensure_local_base_url(base_url)


@pytest.mark.parametrize(
    "base_url",
    ["http://127.0.0.1:8000", "http://localhost:8000", "https://localhost", "http://[::1]:8000"],
)
def test_accepts_local_targets(base_url: str) -> None:
    assert ensure_local_base_url(base_url).startswith(("http://127.0.0.1", "http://localhost", "https://localhost", "http://[::1]"))


def test_normalizes_trailing_slash() -> None:
    assert ensure_local_base_url("http://127.0.0.1:8000/") == "http://127.0.0.1:8000"


def test_builds_url_with_substituted_path_parameters() -> None:
    url = build_local_request_url("http://127.0.0.1:8000", "/orders/{order_id}", {"order_id": 42})
    assert url == "http://127.0.0.1:8000/orders/42"


def test_escapes_path_parameter_values() -> None:
    url = build_local_request_url(
        "http://127.0.0.1:8000",
        "/orders/{order_id}",
        {"order_id": "../admin"},
    )
    assert url == "http://127.0.0.1:8000/orders/..%2Fadmin"


def test_rejects_missing_path_parameters() -> None:
    with pytest.raises(CheckerError, match="Unresolved"):
        build_local_request_url("http://127.0.0.1:8000", "/orders/{order_id}", {})


def test_rejects_unresolved_path_placeholders() -> None:
    with pytest.raises(CheckerError, match="not present"):
        build_local_request_url("http://127.0.0.1:8000", "/orders/{order_id}", {"other": 1})
