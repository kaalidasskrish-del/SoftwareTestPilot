from __future__ import annotations

from urllib.parse import quote, urlsplit

from .errors import CheckerError

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def ensure_local_base_url(base_url: str) -> str:
    """Reject any target that is not a local HTTP(S) endpoint."""
    cleaned = base_url.strip()
    if not cleaned:
        raise CheckerError("Base URL is required.")
    parts = urlsplit(cleaned)
    if parts.scheme not in {"http", "https"}:
        raise CheckerError("Only http:// and https:// targets are supported.")
    if parts.username or parts.password:
        raise CheckerError("Credentials are not allowed in the base URL.")
    host = (parts.hostname or "").lower()
    if host not in _LOCAL_HOSTS:
        raise CheckerError(
            "Only localhost/127.0.0.1 targets are allowed in this brick. "
            f"Got host: {host!r}"
        )
    if parts.query or parts.fragment:
        raise CheckerError("Base URL must not contain a query string or fragment.")
    path = parts.path.rstrip("/")
    return f"{parts.scheme}://{parts.netloc}{path}"


def build_local_request_url(
    base_url: str,
    path: str,
    path_params: dict[str, str | int] | None = None,
) -> str:
    """Build a URL without allowing the request to leave the configured host."""
    if not path.startswith("/"):
        path = "/" + path
    clean_path = "/" + path.lstrip("/")
    for name, value in (path_params or {}).items():
        token = "{" + name + "}"
        if token not in clean_path:
            raise CheckerError(f"Path parameter {name!r} is not present in path {path!r}.")
        clean_path = clean_path.replace(token, quote(str(value), safe=""))
    if "{" in clean_path or "}" in clean_path:
        raise CheckerError(f"Unresolved path parameters remain in path: {clean_path!r}")
    return f"{base_url.rstrip('/')}{clean_path}"
