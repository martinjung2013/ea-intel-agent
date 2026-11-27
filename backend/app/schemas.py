"""API 입출력 스키마."""
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PlanRequest(BaseModel):
    request: str | None = Field(None, description="자연어 수집 요청서 (예: '이 페이지에서 기사 제목과 원문 링크를 3페이지까지')")
    spec: dict[str, Any] | None = Field(None, description="부분/전체 CrawlSpec. 입력값이 자연어 해석보다 우선")
    source_id: str | None = None


class ApproveRequest(BaseModel):
    spec: dict[str, Any] | None = None


class PreviewRequest(BaseModel):
    spec: dict[str, Any]


class JobOut(ORM):
    id: str
    source_id: str | None
    use_case: str | None
    nl_request: str | None
    spec: dict
    plan: dict | None
    status: str
    progress: int
    item_count: int
    new_count: int
    alert_count: int
    export_path: str | None
    error: str | None
    requested_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class DocumentOut(ORM):
    id: str
    job_id: str | None
    use_case: str
    topic: str = "GENERAL"
    title: str
    url: str | None
    fields: dict
    summary: str | None
    sentiment: str
    sentiment_score: float
    impact_score: int
    impact_direction: str
    keywords: list
    stakeholders: list
    collected_at: datetime


class SourceIn(BaseModel):
    name: str
    use_case: str
    topic: str | None = Field(None, description="주제(GENERAL|REAL_ESTATE). 미지정 시 spec.topic")
    spec: dict[str, Any]
    schedule_cron: str | None = None
    enabled: bool = True


class SourceOut(ORM):
    id: str
    name: str
    use_case: str
    topic: str = "GENERAL"
    spec: dict
    schedule_cron: str | None
    enabled: bool
    last_run_at: datetime | None


class AlertRuleIn(BaseModel):
    name: str
    keywords: list[str] = []
    use_case: str | None = None
    min_impact: int = 0
    negative_only: bool = False
    severity: str = "MEDIUM"
    channels: list[str] = ["ui"]
    recipients: list[str] = []
    enabled: bool = True


class AlertRuleOut(AlertRuleIn, ORM):
    id: str


class AlertOut(ORM):
    id: str
    rule_id: str | None
    document_id: str
    severity: str
    message: str
    status: str
    created_at: datetime
    document: DocumentOut | None = None


class StakeholderIn(BaseModel):
    name: str
    category: str
    organization: str | None = None
    stance: str = "NEUTRAL"
    influence: int = 50
    interests: list[str] = []


class StakeholderOut(StakeholderIn, ORM):
    id: str
    mention_count: int
    last_mentioned_at: datetime | None


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=256)


class UserIn(BaseModel):
    username: str = Field(..., pattern=r"^[a-zA-Z0-9._-]{3,64}$")
    display_name: str
    role: str = "analyst"
    password: str


class UserOut(ORM):
    id: str
    username: str
    display_name: str
    role: str
    active: bool
    last_login_at: datetime | None


class Page(BaseModel):
    total: int
    items: list[Any]
