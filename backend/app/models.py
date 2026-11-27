"""ORM 모델. 4대 Use Case(정책·리스크·이해관계자·미디어)를 공통 문서 모델로 통합 관리한다."""
from datetime import UTC, date, datetime
from uuid import uuid4

from sqlalchemy import JSON, BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _uuid() -> str:
    return uuid4().hex


def _now() -> datetime:
    return datetime.now(UTC)


class Source(Base):
    """반복 수집 대상 사이트(크롤링 명세 + 스케줄)."""

    __tablename__ = "sources"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200))
    use_case: Mapped[str] = mapped_column(String(20), index=True)  # POLICY|GEO_RISK|STAKEHOLDER|MEDIA
    topic: Mapped[str] = mapped_column(String(30), index=True, default="GENERAL")  # 주제: GENERAL|REAL_ESTATE …
    spec: Mapped[dict] = mapped_column(JSON)
    schedule_cron: Mapped[str | None] = mapped_column(String(100), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class CrawlJob(Base):
    """한 번의 수집 실행. 상태: PLANNING→AWAITING_APPROVAL→QUEUED→RUNNING→SUCCEEDED|FAILED|CANCELLED."""

    __tablename__ = "crawl_jobs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    source_id: Mapped[str | None] = mapped_column(ForeignKey("sources.id"), nullable=True, index=True)
    use_case: Mapped[str | None] = mapped_column(String(20), nullable=True)
    nl_request: Mapped[str | None] = mapped_column(Text, nullable=True)
    spec: Mapped[dict] = mapped_column(JSON)
    plan: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="PLANNING", index=True)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    item_count: Mapped[int] = mapped_column(Integer, default=0)
    new_count: Mapped[int] = mapped_column(Integer, default=0)
    alert_count: Mapped[int] = mapped_column(Integer, default=0)
    export_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by: Mapped[str] = mapped_column(String(100), default="ui")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Document(Base):
    """수집·분석된 문서(기사, 법안, 보도자료 등)."""

    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("url_hash", name="uq_documents_url_hash"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    job_id: Mapped[str | None] = mapped_column(ForeignKey("crawl_jobs.id"), nullable=True, index=True)
    source_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    use_case: Mapped[str] = mapped_column(String(20), index=True, default="MEDIA")
    topic: Mapped[str] = mapped_column(String(30), index=True, default="GENERAL")
    title: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    url_hash: Mapped[str] = mapped_column(String(64))
    fields: Mapped[dict] = mapped_column(JSON, default=dict)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    sentiment: Mapped[str] = mapped_column(String(10), default="NEUTRAL")  # POSITIVE|NEGATIVE|NEUTRAL
    sentiment_score: Mapped[float] = mapped_column(Float, default=0.0)  # -1.0 ~ 1.0
    impact_score: Mapped[int] = mapped_column(Integer, default=0)  # 0 ~ 100
    impact_direction: Mapped[str] = mapped_column(String(10), default="NEUTRAL")
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    stakeholders: Mapped[list] = mapped_column(JSON, default=list)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    # 데이터 품질(DQ)·부동산 사실 — RAG 색인 여부를 결정
    quality_score: Mapped[float] = mapped_column(Float, default=0.0)
    quality_flags: Mapped[list] = mapped_column(JSON, default=list)
    dq_status: Mapped[str] = mapped_column(String(12), default="PENDING", index=True)  # PENDING|ACCEPTED|QUARANTINED|RELEASED
    facts: Mapped[dict] = mapped_column(JSON, default=dict)
    simhash: Mapped[str | None] = mapped_column(String(16), nullable=True)
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OfficialTrade(Base):
    """공식 실거래가(국토교통부). 수치 답변의 1순위 근거. 해제(cancelled) 거래는 통계에서 제외."""

    __tablename__ = "official_trades"
    __table_args__ = (UniqueConstraint("lawd_cd", "apt_nm", "umd_nm", "area_m2", "floor", "deal_date", "price_won",
                                       name="uq_official_trade"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(30), default="molit_apt_trade")
    lawd_cd: Mapped[str] = mapped_column(String(5), index=True)
    umd_nm: Mapped[str] = mapped_column(String(40), index=True)
    apt_nm: Mapped[str] = mapped_column(String(100), index=True)
    apt_seq: Mapped[str | None] = mapped_column(String(40), nullable=True)
    area_m2: Mapped[float] = mapped_column(Float)
    floor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    price_won: Mapped[int] = mapped_column(BigInteger)
    deal_date: Mapped[date] = mapped_column(Date, index=True)
    build_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)
    dealing_gbn: Mapped[str | None] = mapped_column(String(20), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RagChunk(Base):
    """RAG 검색 단위. embedding(JSON)은 이식용, PostgreSQL에서는 embedding_vec(pgvector) 컬럼을 함께 채운다."""

    __tablename__ = "rag_chunks"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list] = mapped_column(JSON, default=list)
    embed_model: Mapped[str] = mapped_column(String(50), default="hashing")
    topic: Mapped[str] = mapped_column(String(30), default="GENERAL", index=True)
    regions: Mapped[list] = mapped_column(JSON, default=list)
    quality_score: Mapped[float] = mapped_column(Float, default=0.0)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class EvalItem(Base):
    """평가 데이터: synthetic(자동 생성) | feedback(사용자 정정) | human(전문가 작성). 재귀 개선의 기준."""

    __tablename__ = "eval_items"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    question: Mapped[str] = mapped_column(Text)
    expected_answer: Mapped[str] = mapped_column(Text)
    expected_doc_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    kind: Mapped[str] = mapped_column(String(20), default="lookup")  # lookup | numeric | region
    origin: Mapped[str] = mapped_column(String(20), default="synthetic", index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RagConfig(Base):
    """버전 관리되는 검색·생성 설정. status: ACTIVE(운영) | CANDIDATE(개선 루프 산출, 승인 대기) | RETIRED."""

    __tablename__ = "rag_configs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    version: Mapped[int] = mapped_column(Integer, index=True)
    params: Mapped[dict] = mapped_column(JSON)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="CANDIDATE", index=True)
    created_by: Mapped[str] = mapped_column(String(100), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ImprovementRun(Base):
    __tablename__ = "improvement_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    status: Mapped[str] = mapped_column(String(12), default="RUNNING")  # RUNNING|DONE|FAILED
    base_config_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    best_config_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    iterations: Mapped[list] = mapped_column(JSON, default=list)
    recommendations: Mapped[list] = mapped_column(JSON, default=list)
    baseline: Mapped[dict] = mapped_column(JSON, default=dict)
    best: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by: Mapped[str] = mapped_column(String(100), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RagQuery(Base):
    __tablename__ = "rag_queries"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    citations: Mapped[list] = mapped_column(JSON, default=list)
    grounded: Mapped[bool] = mapped_column(Boolean, default=False)
    unsupported: Mapped[list] = mapped_column(JSON, default=list)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    config_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    asked_by: Mapped[str] = mapped_column(String(100), default="anonymous")
    feedback: Mapped[int | None] = mapped_column(Integer, nullable=True)  # +1 / -1
    correction: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class AlertRule(Base):
    __tablename__ = "alert_rules"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200))
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    use_case: Mapped[str | None] = mapped_column(String(20), nullable=True)
    min_impact: Mapped[int] = mapped_column(Integer, default=0)
    negative_only: Mapped[bool] = mapped_column(Boolean, default=False)
    severity: Mapped[str] = mapped_column(String(10), default="MEDIUM")  # LOW|MEDIUM|HIGH|CRITICAL
    channels: Mapped[list] = mapped_column(JSON, default=lambda: ["ui"])
    recipients: Mapped[list] = mapped_column(JSON, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    rule_id: Mapped[str | None] = mapped_column(ForeignKey("alert_rules.id"), nullable=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    severity: Mapped[str] = mapped_column(String(10), default="MEDIUM")
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="OPEN", index=True)  # OPEN|ACKED|CLOSED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    document: Mapped[Document] = relationship(lazy="joined")


class Stakeholder(Base):
    __tablename__ = "stakeholders"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    category: Mapped[str] = mapped_column(String(30))  # 국회의원|정부|시민단체|학계|언론|기업
    organization: Mapped[str | None] = mapped_column(String(200), nullable=True)
    stance: Mapped[str] = mapped_column(String(10), default="NEUTRAL")  # SUPPORT|NEUTRAL|OPPOSE
    influence: Mapped[int] = mapped_column(Integer, default=50)
    interests: Mapped[list] = mapped_column(JSON, default=list)
    mention_count: Mapped[int] = mapped_column(Integer, default=0)
    last_mentioned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class User(Base):
    """로그인 사용자(본인 확인 주체). 역할: admin | analyst | viewer."""

    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    display_name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default="analyst")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(100))
    target: Mapped[str | None] = mapped_column(String(100), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
