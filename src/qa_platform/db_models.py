"""SQLAlchemy models for the platform spine (Brick 1).

Everything the platform must remember lives here: tenants, projects,
environments, requirements, the test catalogue, runs, and results. Evidence
blobs are stored on disk and referenced by path so the database stays small.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    Connection,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Mapper, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Declarative base for all platform tables."""


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    projects: Mapped[list[Project]] = relationship(back_populates="tenant")


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("tenant_id", "key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    key: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    tenant: Mapped[Tenant] = relationship(back_populates="projects")
    environments: Mapped[list[Environment]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    requirements: Mapped[list[Requirement]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    runs: Mapped[list[Run]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )


class Environment(Base):
    __tablename__ = "environments"
    __table_args__ = (UniqueConstraint("project_id", "kind"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    base_url: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    project: Mapped[Project] = relationship(back_populates="environments")


class Requirement(Base):
    __tablename__ = "requirements"
    __table_args__ = (UniqueConstraint("project_id", "key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    key: Mapped[str] = mapped_column(String(64), index=True)
    text: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    project: Mapped[Project] = relationship(back_populates="requirements")
    links: Mapped[list[RequirementTestLink]] = relationship(
        back_populates="requirement", cascade="all, delete-orphan"
    )


class TestCaseRow(Base):
    """A test in the project catalogue, created from planned test ids."""

    __tablename__ = "test_cases"
    __table_args__ = (UniqueConstraint("project_id", "test_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    test_key: Mapped[str] = mapped_column(String(200), index=True)
    name: Mapped[str] = mapped_column(Text)
    operation: Mapped[str] = mapped_column(String(200))
    check: Mapped[str] = mapped_column(String(120))
    risk: Mapped[str] = mapped_column(String(8), default="L0")
    spec_sha256: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    links: Mapped[list[RequirementTestLink]] = relationship(
        back_populates="test_case", cascade="all, delete-orphan"
    )


class RequirementTestLink(Base):
    __tablename__ = "requirement_test_links"
    __table_args__ = (UniqueConstraint("requirement_id", "test_case_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requirement_id: Mapped[int] = mapped_column(ForeignKey("requirements.id"), index=True)
    test_case_id: Mapped[int] = mapped_column(ForeignKey("test_cases.id"), index=True)

    requirement: Mapped[Requirement] = relationship(back_populates="links")
    test_case: Mapped[TestCaseRow] = relationship(back_populates="links")


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    environment_id: Mapped[int | None] = mapped_column(ForeignKey("environments.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(32), default="check")
    base_url: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(32), default="completed")
    spec_title: Mapped[str] = mapped_column(String(200), default="")
    spec_version: Mapped[str] = mapped_column(String(64), default="")
    spec_sha256: Mapped[str] = mapped_column(String(64), default="")
    plan_hash: Mapped[str] = mapped_column(String(64), default="")
    tool_version: Mapped[str] = mapped_column(String(64), default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    summary_total: Mapped[int] = mapped_column(Integer, default=0)
    summary_passed: Mapped[int] = mapped_column(Integer, default=0)
    summary_failed: Mapped[int] = mapped_column(Integer, default=0)
    summary_not_run: Mapped[int] = mapped_column(Integer, default=0)
    report_json: Mapped[str] = mapped_column(Text, default="{}")

    project: Mapped[Project] = relationship(back_populates="runs")
    results: Mapped[list[RunResult]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="RunResult.position",
    )


class RunResult(Base):
    __tablename__ = "run_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    test_key: Mapped[str] = mapped_column(String(200), index=True)
    name: Mapped[str] = mapped_column(Text)
    operation: Mapped[str] = mapped_column(String(200))
    check: Mapped[str] = mapped_column(String(120))
    risk: Mapped[str] = mapped_column(String(8), default="L0")
    outcome: Mapped[str] = mapped_column(String(16), index=True)
    expected: Mapped[str] = mapped_column(Text, default="")
    actual: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_path: Mapped[str | None] = mapped_column(String(500), nullable=True)

    run: Mapped[Run] = relationship(back_populates="results")


class AuditEvent(Base):
    """One immutable governance event.

    ``audit_events`` is append-only: updating or deleting a row raises
    (listeners below). Brick 1 tables are untouched by this model.
    """

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    actor: Mapped[str] = mapped_column(String(200), default="system")
    action: Mapped[str] = mapped_column(String(100), index=True)
    entity_type: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[str] = mapped_column(String(200), index=True)
    detail_json: Mapped[str] = mapped_column(Text, default="{}")


class Approval(Base):
    """A human approval for one planned test, bound to exactly what was approved.

    The binding fields (``target_url``, ``environment``, ``plan_hash``,
    ``expires_at``) must all still match at execution time, otherwise the
    approval is refused (acceptance G2). ``approvals`` rows are mutable only
    through the decision lifecycle; audit records the history.
    """

    __tablename__ = "approvals"
    __table_args__ = (UniqueConstraint("workflow_run_id", "test_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    workflow_run_id: Mapped[str] = mapped_column(String(200))
    test_key: Mapped[str] = mapped_column(String(200))
    target_url: Mapped[str] = mapped_column(String(500))
    environment: Mapped[str] = mapped_column(String(32))
    plan_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    requested_by: Mapped[str] = mapped_column(String(200), default="system")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


@event.listens_for(AuditEvent, "before_update")
def _audit_events_are_append_only(
    mapper: Mapper[AuditEvent], connection: Connection, target: AuditEvent
) -> None:
    """G6: no code path may rewrite an audit event."""
    raise ValueError(
        f"audit event {target.id} cannot be modified: audit_events is append-only"
    )


@event.listens_for(AuditEvent, "before_delete")
def _audit_events_cannot_be_deleted(
    mapper: Mapper[AuditEvent], connection: Connection, target: AuditEvent
) -> None:
    """G6: no code path may remove an audit event."""
    raise ValueError(
        f"audit event {target.id} cannot be deleted: audit_events is append-only"
    )
