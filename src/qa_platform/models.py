from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


def utcnow() -> datetime:
    return datetime.now(UTC)


class RiskLevel(StrEnum):
    L0_READ_ONLY = "L0"
    L1_REVERSIBLE = "L1"
    L2_DESTRUCTIVE = "L2"
    L3_PRODUCTION_IMPACTING = "L3"


class EnvironmentKind(StrEnum):
    EPHEMERAL = "ephemeral"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class HttpMethod(StrEnum):
    GET = "GET"
    POST = "POST"
    PUT = "PUT"
    PATCH = "PATCH"
    DELETE = "DELETE"
    HEAD = "HEAD"
    OPTIONS = "OPTIONS"


class TestOutcome(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    NOT_RUN = "not_run"


class ApiRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: HttpMethod
    path: str
    path_params: dict[str, str | int] = Field(default_factory=dict)
    query_params: dict[str, str | int | bool] = Field(default_factory=dict)
    json_body: Any | None = None


class TestCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    operation: str
    check: str
    description: str
    request: ApiRequest | None = None
    expected_status: int | None = None
    expected_response_schema: dict[str, Any] | None = None
    risk: RiskLevel = RiskLevel.L0_READ_ONLY
    not_run_reason: str | None = None


class TestPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    spec_title: str
    spec_version: str
    spec_sha256: str
    base_url: str
    cases: list[TestCase] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=utcnow)


class RecordedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: HttpMethod
    url: str
    json_body: Any | None = None


class RecordedResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status_code: int | None = None
    content_type: str | None = None
    body: Any | None = None
    elapsed_ms: float | None = None
    error: str | None = None


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request: RecordedRequest | None = None
    response: RecordedResponse | None = None


class TestResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    test_id: str
    name: str
    operation: str
    check: str
    risk: RiskLevel
    outcome: TestOutcome
    expected: str
    actual: str
    reason: str | None = None
    evidence: Evidence | None = None


class RunSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    passed: int
    failed: int
    not_run: int


class RunReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_version: str = "1.0"
    title: str
    spec_title: str
    spec_version: str
    spec_sha256: str
    plan_hash: str
    base_url: str
    generated_at: datetime = Field(default_factory=utcnow)
    summary: RunSummary
    results: list[TestResult]
    gaps: list[str] = Field(default_factory=list)
