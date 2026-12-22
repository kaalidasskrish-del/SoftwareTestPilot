"""Database engine, sessions, and bootstrap.

The engine is created lazily from `settings.database_url()` so tests can point
the process at a temporary database before the first query runs.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from .db_models import Base, Project, Tenant, utcnow
from .settings import DEFAULT_PROJECT_KEY, DEFAULT_TENANT_SLUG, database_url


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    url = database_url()
    kwargs: dict[str, object] = {"future": True, "echo": False}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    return create_engine(url, **kwargs)


def reset_engine() -> None:
    """Dispose of the cached engine (used by tests when the URL changes)."""
    get_engine.cache_clear()


def new_session() -> Session:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)()


@contextmanager
def session_scope() -> Iterator[Session]:
    session = new_session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_database(session: Session | None = None) -> None:
    """Create tables and seed the local development tenant and sample project."""
    owns_session = session is None
    db = session or new_session()
    try:
        Base.metadata.create_all(get_engine())
        _seed(db)
        if owns_session:
            db.commit()
    finally:
        if owns_session:
            db.close()


def seed_defaults() -> None:
    """Seed the default tenant and sample project if they are missing.

    Used by ``qa_platform db upgrade`` *after* Alembic has built the schema.
    Unlike :func:`init_database` this never calls ``create_all``: schema comes
    from migrations only, so a model that drifted from its migration fails
    loudly instead of silently patching the database.
    """
    db = new_session()
    try:
        _seed(db)
        db.commit()
    finally:
        db.close()


def _seed(session: Session) -> None:
    tenant = session.scalar(select(Tenant).where(Tenant.slug == DEFAULT_TENANT_SLUG))
    if tenant is None:
        tenant = Tenant(slug=DEFAULT_TENANT_SLUG, name="Default tenant", created_at=utcnow())
        session.add(tenant)
        session.flush()

    project = session.scalar(
        select(Project).where(
            Project.tenant_id == tenant.id,
            Project.key == DEFAULT_PROJECT_KEY,
        )
    )
    if project is None:
        session.add(
            Project(
                tenant_id=tenant.id,
                key=DEFAULT_PROJECT_KEY,
                name="Sample Orders API",
                description="Brick 0 sample API with three planted bugs.",
                created_at=utcnow(),
            )
        )


def get_tenant(session: Session, slug: str) -> Tenant | None:
    return session.scalar(select(Tenant).where(Tenant.slug == slug))
