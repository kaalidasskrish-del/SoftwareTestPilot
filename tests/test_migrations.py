"""Migration gates for Brick 2 (acceptance G5).

Two schema paths must stay identical:

- ``Base.metadata.create_all`` — how tests and ``init_database()`` build DBs.
- ``alembic upgrade head`` — the deployment path (``qa_platform db upgrade``).

If a model changes without a matching migration (or vice versa), these tests
fail, so schema drift can never reach CI silently.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, func, inspect, select, text

from qa_platform.cli import main
from qa_platform.db_models import Base, Project, Tenant

REPO_ROOT = Path(__file__).resolve().parents[1]


def _alembic_config() -> Config:
    return Config(str(REPO_ROOT / "alembic.ini"))


def _schema_signature(url: str) -> dict[str, Any]:
    """Describe every user table in a database so two schemas can be compared."""
    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        schema: dict[str, Any] = {}
        for table in sorted(inspector.get_table_names()):
            if table == "alembic_version":
                continue
            schema[table] = {
                "columns": [
                    (column["name"], str(column["type"]), column["nullable"])
                    for column in inspector.get_columns(table)
                ],
                "pk": tuple(inspector.get_pk_constraint(table)["constrained_columns"] or []),
                "foreign_keys": sorted(
                    (
                        tuple(fk["constrained_columns"]),
                        fk["referred_table"],
                        tuple(fk["referred_columns"]),
                    )
                    for fk in inspector.get_foreign_keys(table)
                ),
                "unique": sorted(
                    tuple(constraint["column_names"])
                    for constraint in inspector.get_unique_constraints(table)
                ),
                "indexes": sorted(
                    (index["name"], tuple(index["column_names"]), index["unique"])
                    for index in inspector.get_indexes(table)
                ),
            }
        return schema
    finally:
        engine.dispose()


def _table_names(engine: Engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def test_alembic_schema_is_identical_to_the_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    direct_url = f"sqlite:///{(tmp_path / 'direct.sqlite3').as_posix()}"
    migrated_url = f"sqlite:///{(tmp_path / 'migrated.sqlite3').as_posix()}"

    # Path 1: models only (how every test database is built today).
    Base.metadata.create_all(create_engine(direct_url))

    # Path 2: Alembic only (how deployments must build databases).
    monkeypatch.setenv("QA_DATABASE_URL", migrated_url)
    command.upgrade(_alembic_config(), "head")

    direct = _schema_signature(direct_url)
    migrated = _schema_signature(migrated_url)
    assert direct, "model path created no tables"
    assert migrated == direct, (
        "Alembic schema differs from the models — run "
        "`alembic revision --autogenerate` and review the migration."
    )


def test_alembic_downgrade_removes_every_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The recorded downgrade path must also work (CI runs it, nobody is trapped)."""
    url = f"sqlite:///{(tmp_path / 'down.sqlite3').as_posix()}"
    monkeypatch.setenv("QA_DATABASE_URL", url)
    command.upgrade(_alembic_config(), "head")
    command.downgrade(_alembic_config(), "base")

    engine = create_engine(url)
    try:
        remaining = _table_names(engine)
    finally:
        engine.dispose()
    assert remaining <= {"alembic_version"}, f"tables survived downgrade: {remaining}"


def test_db_upgrade_command_migrates_and_seeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`qa_platform db upgrade` is the deployment entry point: migrate + seed."""
    url = f"sqlite:///{(tmp_path / 'cli.sqlite3').as_posix()}"
    monkeypatch.setenv("QA_DATABASE_URL", url)
    monkeypatch.chdir(REPO_ROOT)

    exit_code = main(["db", "upgrade"])
    captured = capsys.readouterr()
    assert exit_code == 0, captured.err
    assert "Database migrated" in captured.out

    engine = create_engine(url)
    try:
        tables = _table_names(engine)
        # Every Brick 1 table exists — migration created the real schema.
        assert {"tenants", "projects", "runs", "run_results"} <= tables

        head = ScriptDirectory.from_config(_alembic_config()).get_current_head()
        with engine.connect() as conn:
            version = conn.scalar(text("select version_num from alembic_version"))
            assert version == head, "alembic_version does not record head"
            # Default tenant + sample project were seeded exactly once.
            assert conn.scalar(select(func.count()).select_from(Tenant)) == 1
            assert conn.scalar(select(func.count()).select_from(Project)) == 1
    finally:
        engine.dispose()

    # Running again must be a safe no-op (migrations skip, seeding is idempotent).
    assert main(["db", "upgrade"]) == 0
    assert main(["db", "upgrade"]) == 0


def test_schema_signature_detects_a_missing_table(tmp_path: Path) -> None:
    """Guard the guard: the parity comparison must actually notice drift."""
    full_url = f"sqlite:///{(tmp_path / 'full.sqlite3').as_posix()}"
    partial_url = f"sqlite:///{(tmp_path / 'partial.sqlite3').as_posix()}"
    Base.metadata.create_all(create_engine(full_url))

    # Build a second database from the same models minus the `runs` table.
    partial_engine = create_engine(partial_url)
    try:
        Base.metadata.create_all(
            partial_engine,
            tables=[t for t in Base.metadata.sorted_tables if t.name != "runs"],
        )
        assert "runs" not in _table_names(partial_engine)
    finally:
        partial_engine.dispose()

    assert "runs" in _schema_signature(full_url)
    assert "runs" not in _schema_signature(partial_url)
