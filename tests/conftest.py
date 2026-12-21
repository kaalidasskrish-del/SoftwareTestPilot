from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from qa_platform.storage import reset_engine


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Point every test at a temporary database and evidence directory."""
    data = tmp_path / "qa-data"
    monkeypatch.setenv("QA_DATA_DIR", str(data))
    reset_engine()
    yield data
    reset_engine()
