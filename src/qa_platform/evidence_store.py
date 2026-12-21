"""Evidence object storage (local directory implementation).

Each test result's request/response proof is written as one JSON object under
`<evidence_dir>/<run_id>/<test_key>.json`. The database stores only the path,
so reports stay small and evidence can later move to S3-compatible storage
without changing the report format.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .settings import evidence_dir

_SAFE_SEGMENT = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_segment(value: str) -> str:
    cleaned = _SAFE_SEGMENT.sub("_", value).strip("._") or "item"
    return cleaned[:120]


class EvidenceStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or evidence_dir()

    def write(self, run_id: str, test_key: str, payload: dict[str, Any]) -> str:
        run_dir = self.root / _safe_segment(run_id)
        run_dir.mkdir(parents=True, exist_ok=True)
        path = run_dir / f"{_safe_segment(test_key)}.json"
        path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n",
            encoding="utf-8",
        )
        return str(path)

    def read(self, run_id: str, test_key: str) -> dict[str, Any] | None:
        path = self.root / _safe_segment(run_id) / f"{_safe_segment(test_key)}.json"
        if not path.is_file():
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else None

    def read_path(self, path: str) -> dict[str, Any] | None:
        candidate = Path(path)
        if not candidate.is_absolute():
            candidate = self.root / path
        if not candidate.is_file():
            return None
        payload = json.loads(candidate.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else None
