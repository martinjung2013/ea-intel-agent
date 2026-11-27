"""REST API (프론트엔드 Vue3, MCP 서버, Hermes가 공통으로 사용)."""
import json
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from itertools import combinations
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.analysis import analyze_rows
from app.auth import _DUMMY_HASH as DUMMY_HASH
from app.auth import (
    COOKIE_NAME,
    ROLES,
    Principal,
    clear_failures,
    create_session,
    destroy_session,
    hash_password,
    is_locked,
    register_failure,
    require_admin,
    require_execution,
    require_operator,
    require_principal,
    validate_password_policy,
    verify_password,
)
from app.config import get_settings
from app.crawler.export import to_csv
from app.crawler.extractor import count_matches, extract
from app.crawler.fetcher import fetch_static
from app.crawler.spec import TOPIC_LABELS, USE_CASE_LABELS, CrawlSpec
from app.db import get_session
from app.infra.bus import get_bus
from app.infra.cache import get_cache
from app.models import Alert, AlertRule, AuditLog, CrawlJob, Document, Source, Stakeholder, User
from app.schemas import (
    AlertOut,
    AlertRuleIn,
    AlertRuleOut,
    ApproveRequest,
    DocumentOut,
    JobOut,
    LoginRequest,
    Page,
    PlanRequest,
    PreviewRequest,
    SourceIn,
    SourceOut,
    StakeholderIn,
    StakeholderOut,
    UserIn,
    UserOut,
)
from app.services import jobs as job_svc

router = APIRouter(prefix="/api", dependencies=[Depends(require_principal)])
public_router = APIRouter(prefix="/api")
DB = Depends(get_session)
OPERATOR = Depends(require_operator)
EXECUTE = Depends(require_execution)


# ---------- 인증(본인 확인)·세션 ----------
def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@public_router.post("/auth/login")
async def login(body: LoginRequest, request: Request, db: AsyncSession = DB):
    s = get_settings()
    username = body.username.strip()
    if await is_locked(username):
        raise HTTPException(429, f"로그인 실패가 반복되어 {s.login_lockout_sec // 60}분간 잠겼습니다")
    user = await db.scalar(select(User).where(User.username == username))
    ok = verify_password(body.password, user.password_hash if user else DUMMY_HASH) and bool(user and user.active)
    if not ok:
        await register_failure(username)
        db.add(AuditLog(actor=username, action="auth.login_failed", target=None, detail={"ip": _client_ip(request)}))
        await db.commit()
        raise HTTPException(401, "아이디 또는 비밀번호가 올바르지 않습니다")
    await clear_failures(username)
    user.last_login_at = datetime.now(UTC)
    db.add(AuditLog(actor=user.username, action="auth.login", target=user.id, detail={"ip": _client_ip(request)}))
    await db.commit()
    token = await create_session(user.id, user.username, user.role)
    payload = {"username": user.username, "display_name": user.display_name, "role": user.role,
               "idle_ttl_sec": s.session_idle_ttl_sec}
    resp = Response(json.dumps(payload, ensure_ascii=False), media_type="application/json")
    resp.set_cookie(COOKIE_NAME, token, httponly=True, samesite="strict", secure=s.session_cookie_secure, path="/")
    return resp


@public_router.post("/auth/logout", status_code=204)
async def logout(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if token:
        await destroy_session(token)
    resp = Response(status_code=204)
    resp.delete_cookie(COOKIE_NAME, path="/")
    return resp


@public_router.get("/auth/me")
async def me(p: Principal = Depends(require_principal)):
    s = get_settings()
    can_exec = p.role in ("admin", "analyst", "service") and (
        s.llm_enabled or not s.rule_mode_requires_user or p.is_user)
    return {"username": p.name, "role": p.role, "kind": p.kind, "idle_ttl_sec": s.session_idle_ttl_sec,
            "can_execute": can_exec}


@router.get("/auth/users", response_model=list[UserOut])
async def list_users(db: AsyncSession = DB, _: Principal = Depends(require_admin)):
    return (await db.scalars(select(User).order_by(User.created_at))).all()


@router.post("/auth/users", response_model=UserOut, status_code=201)
async def create_user(body: UserIn, db: AsyncSession = DB, admin: Principal = Depends(require_admin)):
    if body.role not in ROLES:
        raise HTTPException(422, f"역할은 {ROLES} 중 하나여야 합니다")
    try:
        validate_password_policy(body.password)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    if await db.scalar(select(User).where(User.username == body.username)):
        raise HTTPException(409, "이미 있는 아이디입니다")
    u = User(username=body.username, display_name=body.display_name, role=body.role,
             password_hash=hash_password(body.password))
    db.add(u)
    await db.flush()
    db.add(AuditLog(actor=admin.name, action="auth.user_create", target=u.id, detail={"role": body.role}))
    await db.commit()
    await db.refresh(u)
    return u


# ---------- 메타 / 대시보드 ----------
@public_router.get("/meta")
async def meta():
    s = get_settings()
    return {"use_cases": USE_CASE_LABELS, "topics": TOPIC_LABELS, "llm_enabled": s.llm_enabled,
            "llm_model": s.llm_model if s.llm_enabled else None, "kafka": bool(s.kafka_bootstrap),
            "redis": bool(s.redis_url), "env": s.env, "auth_required": s.auth_required,
            "session_idle_ttl_sec": s.session_idle_ttl_sec,
            "rule_mode_requires_user": (not s.llm_enabled) and s.rule_mode_requires_user}


@router.get("/dashboard/summary")
async def dashboard_summary(db: AsyncSession = DB, days: int = 14):
    now = datetime.now(UTC)
    since = now - timedelta(days=days)
    docs = (await db.scalars(select(Document).where(Document.collected_at >= since))).all()
    by_uc: dict[str, dict] = {}
    for uc, label in USE_CASE_LABELS.items():
        ds = sorted((d for d in docs if d.use_case == uc), key=lambda d: d.collected_at, reverse=True)
        sent = Counter(d.sentiment for d in ds)
        by_uc[uc] = {
            "label": label, "count": len(ds),
            "sentiment": {k: sent.get(k, 0) for k in ("POSITIVE", "NEUTRAL", "NEGATIVE")},
            "avg_impact": round(sum(d.impact_score for d in ds) / len(ds), 1) if ds else 0,
            "top_keywords": [k for k, _ in Counter(k for d in ds for k in d.keywords or []).most_common(6)],
            "latest": [DocumentOut.model_validate(d).model_dump(mode="json") for d in ds[:5]],
        }
    by_topic = {}
    for tp, label in TOPIC_LABELS.items():
        ds = [d for d in docs if (d.topic or "GENERAL") == tp]
        by_topic[tp] = {"label": label, "count": len(ds),
                        "negative": sum(d.sentiment == "NEGATIVE" for d in ds),
                        "avg_impact": round(sum(d.impact_score for d in ds) / len(ds), 1) if ds else 0}
    trend: dict[str, Counter] = defaultdict(Counter)
    for d in docs:
        trend[d.collected_at.date().isoformat()][d.sentiment] += 1
    open_alerts = await db.scalar(select(func.count()).select_from(Alert).where(Alert.status == "OPEN"))
    running = await db.scalar(select(func.count()).select_from(CrawlJob).where(CrawlJob.status.in_(["QUEUED", "RUNNING"])))
    pending = await db.scalar(select(func.count()).select_from(CrawlJob).where(CrawlJob.status == "AWAITING_APPROVAL"))
    total = await db.scalar(select(func.count()).select_from(Document))
    today = sum(1 for d in docs if d.collected_at.date() == now.date())
    return {
        "kpi": {"total_documents": total, "today_documents": today, "open_alerts": open_alerts,
                "running_jobs": running, "awaiting_approval": pending,
                "negative_ratio": round(sum(d.sentiment == "NEGATIVE" for d in docs) / len(docs), 3) if docs else 0},
        "use_cases": by_uc,
        "topics": by_topic,
        "trend": [{"date": k, **{s: v.get(s, 0) for s in ("POSITIVE", "NEUTRAL", "NEGATIVE")}} for k, v in sorted(trend.items())],
    }


# ---------- 에이전트 계획 / 미리보기 ----------
@router.post("/agent/plan", response_model=JobOut)
async def agent_plan(body: PlanRequest, actor: Principal = EXECUTE):
    if not body.request and not (body.spec or {}).get("url"):
        raise HTTPException(422, "자연어 요청서 또는 URL이 필요합니다")
    return await job_svc.create_plan(body.request, body.spec, body.source_id, requested_by=actor.name)


@router.post("/crawl/preview")
async def crawl_preview(body: PreviewRequest, _: Principal = EXECUTE):
    """선택자 즉시 검증(영상의 F12 → Ctrl+F 개수 확인 단계 대체). 정적 HTML 기준."""
    try:
        spec = CrawlSpec.model_validate(body.spec)
    except Exception as e:
        raise HTTPException(422, f"명세 오류: {e}") from e
    try:
        html = await fetch_static(str(spec.url))
    except Exception as e:
        raise HTTPException(502, f"페이지 수집 실패: {e}") from e
    counts = {}
    for f in spec.fields:
        sel = f"{spec.item_selector} {f.selector}" if spec.item_selector else f.selector
        try:
            counts[f.name] = count_matches(html, sel)
        except Exception:
            counts[f.name] = -1
    more = None
    if spec.pagination.more_button_selector:
        more = count_matches(html, spec.pagination.more_button_selector)
    rows = extract(html, spec)
    return {"counts": counts, "more_button_found": more, "rows": rows[:20], "total": len(rows)}


# ---------- 작업 ----------
@router.get("/jobs", response_model=Page)
async def list_jobs(db: AsyncSession = DB, status: str | None = None, limit: int = Query(50, le=200), offset: int = 0):
    q = select(CrawlJob)
    if status:
        q = q.where(CrawlJob.status == status)
    total = await db.scalar(select(func.count()).select_from(q.subquery()))
    rows = (await db.scalars(q.order_by(CrawlJob.created_at.desc()).limit(limit).offset(offset))).all()
    return Page(total=total, items=[JobOut.model_validate(r) for r in rows])


@router.get("/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: str, db: AsyncSession = DB):
    job = await db.get(CrawlJob, job_id)
    if not job:
        raise HTTPException(404, "작업 없음")
    return job


@router.get("/jobs/{job_id}/status")
async def job_status(job_id: str, db: AsyncSession = DB):
    cached = await get_cache().get(f"job:{job_id}:status")
    if cached:
        return json.loads(cached)
    job = await db.get(CrawlJob, job_id)
    if not job:
        raise HTTPException(404, "작업 없음")
    return {"id": job.id, "status": job.status, "progress": job.progress, "item_count": job.item_count,
            "new_count": job.new_count, "alert_count": job.alert_count, "error": job.error}


@router.post("/jobs/{job_id}/approve", response_model=JobOut)
async def approve(job_id: str, body: ApproveRequest | None = None, actor: Principal = EXECUTE):
    try:
        return await job_svc.approve_job(job_id, body.spec if body else None, actor=actor.name)
    except job_svc.JobStateError as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, f"명세 오류: {e}") from e


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
async def cancel(job_id: str, actor: Principal = OPERATOR):
    try:
        return await job_svc.cancel_job(job_id, actor=actor.name)
    except job_svc.JobStateError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/jobs/{job_id}/export")
async def job_export(job_id: str, db: AsyncSession = DB):
    job = await db.get(CrawlJob, job_id)
    if not job or not job.export_path or not Path(job.export_path).exists():  # noqa: ASYNC240
        raise HTTPException(404, "내보내기 파일이 없습니다")
    p = Path(job.export_path)
    return FileResponse(p, filename=p.name, media_type="text/csv" if p.suffix == ".csv" else "application/json")


# ---------- 문서 ----------
def _doc_query(use_case, sentiment, q, min_impact, job_id, topic=None):
    stmt = select(Document)
    if topic:
        stmt = stmt.where(Document.topic == topic)
    if use_case:
        stmt = stmt.where(Document.use_case == use_case)
    if sentiment:
        stmt = stmt.where(Document.sentiment == sentiment)
    if min_impact:
        stmt = stmt.where(Document.impact_score >= min_impact)
    if job_id:
        stmt = stmt.where(Document.job_id == job_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Document.title.ilike(like), Document.summary.ilike(like)))
    return stmt


@router.get("/documents", response_model=Page)
async def list_documents(db: AsyncSession = DB, use_case: str | None = None, sentiment: str | None = None,
                         q: str | None = None, min_impact: int = 0, job_id: str | None = None,
                         topic: str | None = None, limit: int = Query(50, le=500), offset: int = 0):
    stmt = _doc_query(use_case, sentiment, q, min_impact, job_id, topic)
    total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = (await db.scalars(stmt.order_by(Document.collected_at.desc()).limit(limit).offset(offset))).all()
    return Page(total=total, items=[DocumentOut.model_validate(r) for r in rows])


@router.get("/documents/export.csv")
async def export_documents(db: AsyncSession = DB, use_case: str | None = None, sentiment: str | None = None,
                           q: str | None = None, min_impact: int = 0, job_id: str | None = None,
                           topic: str | None = None):
    rows = (await db.scalars(_doc_query(use_case, sentiment, q, min_impact, job_id, topic)
                             .order_by(Document.collected_at.desc()).limit(10000))).all()
    cols = ["title", "url", "use_case", "topic", "sentiment", "impact_score", "keywords", "summary", "collected_at"]
    data = [{"title": d.title, "url": d.url, "use_case": d.use_case, "topic": d.topic, "sentiment": d.sentiment,
             "impact_score": d.impact_score, "keywords": ";".join(d.keywords or []), "summary": d.summary,
             "collected_at": d.collected_at.isoformat()} for d in rows]
    body = "﻿" + to_csv(data, cols, include_timestamp=False)
    return Response(body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=documents.csv"})


@router.post("/analyze/text")
async def analyze_text(payload: dict):
    text = str(payload.get("text") or "")[:5000]
    if not text:
        raise HTTPException(422, "text가 필요합니다")
    res = await analyze_rows([{"title": text}], payload.get("use_case") or "MEDIA", payload.get("watchlist") or [], [])
    return res[0].model_dump()


# ---------- 소스(정기 수집) ----------
@router.get("/sources", response_model=list[SourceOut])
async def list_sources(db: AsyncSession = DB, topic: str | None = None):
    q = select(Source)
    if topic:
        q = q.where(Source.topic == topic)
    return (await db.scalars(q.order_by(Source.created_at.desc()))).all()


@router.post("/sources", response_model=SourceOut, status_code=201)
async def create_source(body: SourceIn, db: AsyncSession = DB, actor: Principal = EXECUTE):
    spec = _spec_or_422(body)
    _validate_cron(body.schedule_cron)
    src = Source(name=body.name, use_case=body.use_case, topic=spec.topic, spec=spec.model_dump(mode="json"),
                 schedule_cron=body.schedule_cron, enabled=body.enabled)
    db.add(src)
    await db.flush()
    db.add(AuditLog(actor=actor.name, action="source.create", target=src.id,
                    detail={"topic": src.topic, "cron": src.schedule_cron}))
    await db.commit()
    await db.refresh(src)
    return src


@router.put("/sources/{source_id}", response_model=SourceOut)
async def update_source(source_id: str, body: SourceIn, db: AsyncSession = DB, _: Principal = EXECUTE):
    src = await db.get(Source, source_id)
    if not src:
        raise HTTPException(404, "소스 없음")
    _validate_cron(body.schedule_cron)
    src.name, src.use_case, src.schedule_cron, src.enabled = body.name, body.use_case, body.schedule_cron, body.enabled
    spec = _spec_or_422(body)
    src.spec, src.topic = spec.model_dump(mode="json"), spec.topic
    await db.commit()
    await db.refresh(src)
    return src


@router.delete("/sources/{source_id}", status_code=204)
async def delete_source(source_id: str, db: AsyncSession = DB, _: Principal = OPERATOR):
    src = await db.get(Source, source_id)
    if src:
        # 작업 이력은 보존하고 소스 연결만 해제(외래키 위반으로 삭제가 실패하던 결함 수정)
        await db.execute(update(CrawlJob).where(CrawlJob.source_id == source_id).values(source_id=None))
        await db.delete(src)
        await db.commit()


@router.post("/sources/{source_id}/run", response_model=JobOut)
async def run_source(source_id: str, actor: Principal = EXECUTE):
    try:
        return await job_svc.run_source_now(source_id, actor=actor.name)
    except job_svc.JobStateError as e:
        raise HTTPException(404, str(e)) from e


def _spec_or_422(body: SourceIn) -> CrawlSpec:
    try:
        return CrawlSpec.model_validate({**body.spec, **({"topic": body.topic} if body.topic else {})})
    except ValueError as e:  # pydantic ValidationError 포함
        raise HTTPException(422, f"명세 오류: {e}") from e


def _validate_cron(expr: str | None) -> None:
    if expr:
        from croniter import croniter

        if not croniter.is_valid(expr):
            raise HTTPException(422, f"잘못된 cron 표현식: {expr}")


# ---------- 알림 ----------
@router.get("/alerts", response_model=Page)
async def list_alerts(db: AsyncSession = DB, status: str | None = None, severity: str | None = None,
                      limit: int = Query(50, le=200), offset: int = 0):
    stmt = select(Alert)
    if status:
        stmt = stmt.where(Alert.status == status)
    if severity:
        stmt = stmt.where(Alert.severity == severity)
    total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = (await db.scalars(stmt.order_by(Alert.created_at.desc()).limit(limit).offset(offset))).unique().all()
    return Page(total=total, items=[AlertOut.model_validate(r) for r in rows])


@router.post("/alerts/{alert_id}/ack", response_model=AlertOut)
async def ack_alert(alert_id: str, db: AsyncSession = DB, _: Principal = OPERATOR):
    al = await db.get(Alert, alert_id)
    if not al:
        raise HTTPException(404, "알림 없음")
    al.status = "ACKED"
    await db.commit()
    await db.refresh(al)
    return al


@router.get("/alert-rules", response_model=list[AlertRuleOut])
async def list_rules(db: AsyncSession = DB):
    return (await db.scalars(select(AlertRule))).all()


@router.post("/alert-rules", response_model=AlertRuleOut, status_code=201)
async def create_rule(body: AlertRuleIn, db: AsyncSession = DB, _: Principal = OPERATOR):
    r = AlertRule(**body.model_dump())
    db.add(r)
    await db.commit()
    await db.refresh(r)
    return r


@router.put("/alert-rules/{rule_id}", response_model=AlertRuleOut)
async def update_rule(rule_id: str, body: AlertRuleIn, db: AsyncSession = DB, _: Principal = OPERATOR):
    r = await db.get(AlertRule, rule_id)
    if not r:
        raise HTTPException(404, "규칙 없음")
    for k, v in body.model_dump().items():
        setattr(r, k, v)
    await db.commit()
    await db.refresh(r)
    return r


@router.delete("/alert-rules/{rule_id}", status_code=204)
async def delete_rule(rule_id: str, db: AsyncSession = DB, _: Principal = OPERATOR):
    r = await db.get(AlertRule, rule_id)
    if r:
        await db.delete(r)
        await db.commit()


# ---------- 이해관계자 ----------
@router.get("/stakeholders", response_model=list[StakeholderOut])
async def list_stakeholders(db: AsyncSession = DB):
    return (await db.scalars(select(Stakeholder).order_by(Stakeholder.influence.desc()))).all()


@router.post("/stakeholders", response_model=StakeholderOut, status_code=201)
async def create_stakeholder(body: StakeholderIn, db: AsyncSession = DB, _: Principal = OPERATOR):
    s = Stakeholder(**body.model_dump())
    db.add(s)
    await db.commit()
    await db.refresh(s)
    return s


@router.get("/stakeholders/network")
async def stakeholder_network(db: AsyncSession = DB, days: int = 90):
    """동시 언급(co-mention) 기반 네트워크 → KOL 식별(가중 연결 중심성)."""
    since = datetime.now(UTC) - timedelta(days=days)
    docs = (await db.scalars(select(Document).where(Document.collected_at >= since))).all()
    people = {s.name: s for s in (await db.scalars(select(Stakeholder))).all()}
    edges: Counter = Counter()
    for d in docs:
        names = sorted({n for n in d.stakeholders or [] if n in people})
        for a, b in combinations(names, 2):
            edges[(a, b)] += 1
    degree: Counter = Counter()
    for (a, b), w in edges.items():
        degree[a] += w
        degree[b] += w
    nodes = [{"id": n, "category": s.category, "stance": s.stance, "influence": s.influence,
              "mentions": s.mention_count, "centrality": degree.get(n, 0)} for n, s in people.items()]
    return {"nodes": nodes, "edges": [{"source": a, "target": b, "weight": w} for (a, b), w in edges.items()],
            "kol": [n for n, _ in degree.most_common(5)]}


health_router = APIRouter()


@health_router.get("/health")
async def health():
    return {"status": "ok"}


@health_router.get("/ready")
async def ready(db: AsyncSession = DB):
    checks = {"db": False, "cache": False, "bus": "kafka" if get_bus().kafka else "in-memory"}
    try:
        await db.execute(select(1))
        checks["db"] = True
    except Exception:
        pass
    checks["cache"] = await get_cache().ping()
    ok = checks["db"] and checks["cache"]
    return Response(json.dumps({"ready": ok, **checks}), status_code=200 if ok else 503, media_type="application/json")
