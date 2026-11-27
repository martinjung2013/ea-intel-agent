"""RAG·데이터 품질·평가·재귀 개선 API."""
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import Principal, require_admin, require_operator, require_principal
from app.db import PGVECTOR, get_session
from app.infra.bus import TOPIC_IMPROVE_REQUESTED, TOPIC_OFFICIAL_SYNC, get_bus
from app.models import AuditLog, Document, EvalItem, ImprovementRun, RagChunk, RagConfig, RagQuery
from app.official import service as official_svc
from app.official.regions import GROUPS, LAWD_CODES
from app.rag.answer_graph import answer
from app.rag.boundary import REJECT_MESSAGE, internal_identifier_kind
from app.rag.config_service import get_active, promote
from app.rag.evaluation import evaluate, generate_items
from app.rag.indexer import assess_and_index

rag_router = APIRouter(prefix="/api", dependencies=[Depends(require_principal)])
DB = Depends(get_session)
OPERATOR = Depends(require_operator)


class AskIn(BaseModel):
    question: str = Field(..., min_length=2, max_length=500)
    topic: str | None = "REAL_ESTATE"
    region: str | None = None


class OfficialSyncIn(BaseModel):
    districts: list[str] | None = Field(None, description='예: ["서울 강남구"]. 비우면 설정값/서울 전체')
    months: list[str] | None = Field(None, description='YYYYMM 목록. 비우면 최근 N개월')


class FeedbackIn(BaseModel):
    rating: int = Field(..., ge=-1, le=1)
    correction: str | None = Field(None, max_length=1000)


# ---------- 활용: 하이브리드 RAG 질의 ----------
@rag_router.post("/rag/ask")
async def rag_ask(body: AskIn, db: AsyncSession = DB, p: Principal = Depends(require_principal)):
    # 내부 식별자가 든 질문은 저장·검색·LLM 전송 전에 거부한다(DEC-42 B2). 원문은 응답·로그에 남기지 않는다.
    kind = internal_identifier_kind(body.question) or internal_identifier_kind(body.region or "")
    if kind:
        db.add(AuditLog(actor=p.name, action="rag.ask.rejected", target="-", detail={"reason": kind}))
        await db.commit()
        raise HTTPException(422, REJECT_MESSAGE)
    cfg = await get_active()
    topic = body.topic or None
    r = await answer(body.question, cfg.params, topic=topic, region=body.region)
    if not r["citations"] and topic:  # 주제 색인이 비어 있으면 전체에서 재검색
        r = await answer(body.question, cfg.params, topic=None, region=body.region)
    q = RagQuery(question=body.question, answer=r["answer"], citations=r["citations"], grounded=r["grounded"],
                 unsupported=r["unsupported"], confidence=r["confidence"], config_version=cfg.version,
                 asked_by=p.name, latency_ms=r["latency_ms"])
    db.add(q)
    await db.commit()
    return {"query_id": q.id, "config_version": cfg.version, **r}


@rag_router.post("/rag/queries/{query_id}/feedback")
async def rag_feedback(query_id: str, body: FeedbackIn, db: AsyncSession = DB, p: Principal = Depends(require_principal)):
    """'틀림'+정정은 평가셋(feedback)으로 편입 → 다음 재귀 개선의 기준이 된다."""
    q = await db.get(RagQuery, query_id)
    if not q:
        raise HTTPException(404, "질의 없음")
    q.feedback, q.correction = body.rating, body.correction
    created = False
    if body.rating < 0 and body.correction:
        db.add(EvalItem(question=q.question, expected_answer=body.correction, kind="lookup", origin="feedback",
                        expected_doc_id=None))
        created = True
    db.add(AuditLog(actor=p.name, action="rag.feedback", target=q.id, detail={"rating": body.rating}))
    await db.commit()
    return {"ok": True, "eval_item_created": created}


@rag_router.get("/rag/queries")
async def rag_queries(db: AsyncSession = DB, limit: int = Query(50, le=200)):
    rows = (await db.scalars(select(RagQuery).order_by(RagQuery.created_at.desc()).limit(limit))).all()
    return [{"id": r.id, "question": r.question, "answer": r.answer, "grounded": r.grounded,
             "confidence": r.confidence, "feedback": r.feedback, "config_version": r.config_version,
             "asked_by": r.asked_by, "latency_ms": r.latency_ms, "created_at": r.created_at} for r in rows]


# ---------- 품질: DQ 게이트 ----------
@rag_router.get("/quality/summary")
async def quality_summary(db: AsyncSession = DB):
    docs = (await db.scalars(select(Document))).all()
    status = Counter(d.dq_status for d in docs)
    flags = Counter(f for d in docs for f in (d.quality_flags or []))
    scored = [d.quality_score for d in docs if d.dq_status != "PENDING"]
    buckets = Counter(min(int(s * 10), 9) for s in scored)
    chunks = await db.scalar(select(func.count()).select_from(RagChunk))
    q_total = await db.scalar(select(func.count()).select_from(RagQuery))
    q_grounded = await db.scalar(select(func.count()).select_from(RagQuery).where(RagQuery.grounded.is_(True)))
    q_neg = await db.scalar(select(func.count()).select_from(RagQuery).where(RagQuery.feedback == -1))
    return {
        "documents": len(docs), "status": dict(status), "chunks": chunks,
        "pass_rate": round((status["ACCEPTED"] + status["RELEASED"]) / len(scored), 3) if scored else 0,
        "avg_score": round(sum(scored) / len(scored), 3) if scored else 0,
        "histogram": [{"bucket": f"{b / 10:.1f}~{(b + 1) / 10:.1f}", "count": buckets.get(b, 0)} for b in range(10)],
        "top_flags": [{"flag": f, "count": c} for f, c in flags.most_common(8)],
        "answers": {"total": q_total, "grounded_rate": round(q_grounded / q_total, 3) if q_total else 0,
                    "negative_feedback": q_neg},
        "vector_backend": "pgvector" if PGVECTOR["enabled"] else "memory",
    }


@rag_router.get("/quality/documents")
async def quality_documents(db: AsyncSession = DB, status: str = "QUARANTINED", limit: int = Query(100, le=500)):
    rows = (await db.scalars(select(Document).where(Document.dq_status == status)
                             .order_by(Document.quality_score).limit(limit))).all()
    return [{"id": d.id, "title": d.title, "url": d.url, "quality_score": d.quality_score,
             "quality_flags": d.quality_flags, "dq_status": d.dq_status, "facts": d.facts} for d in rows]


@rag_router.post("/quality/documents/{doc_id}/release")
async def quality_release(doc_id: str, db: AsyncSession = DB, p: Principal = OPERATOR):
    """사람 검토로 격리 해제 → 즉시 색인."""
    d = await db.get(Document, doc_id)
    if not d:
        raise HTTPException(404, "문서 없음")
    d.dq_status = "RELEASED"
    db.add(AuditLog(actor=p.name, action="quality.release", target=d.id, detail={"score": d.quality_score}))
    await db.commit()
    return await assess_and_index([doc_id], reassess=False)


@rag_router.post("/rag/reindex")
async def rag_reindex(p: Principal = OPERATOR, db: AsyncSession = DB):
    stats = await assess_and_index(None)
    db.add(AuditLog(actor=p.name, action="rag.reindex", target=None, detail=stats))
    await db.commit()
    return stats


# ---------- 개선: 데이터 생성·평가·재귀 개선 ----------
@rag_router.post("/eval/generate")
async def eval_generate(n: int = Query(30, ge=1, le=300), _: Principal = OPERATOR):
    return await generate_items(n)


@rag_router.get("/eval/items")
async def eval_items(db: AsyncSession = DB, origin: str | None = None, limit: int = Query(200, le=1000)):
    q = select(EvalItem).where(EvalItem.active.is_(True))
    if origin:
        q = q.where(EvalItem.origin == origin)
    rows = (await db.scalars(q.order_by(EvalItem.created_at.desc()).limit(limit))).all()
    return [{"id": r.id, "question": r.question, "expected_answer": r.expected_answer, "kind": r.kind,
             "origin": r.origin, "expected_doc_id": r.expected_doc_id} for r in rows]


@rag_router.post("/eval/run")
async def eval_run(config_id: str | None = None, use_llm: bool = False, db: AsyncSession = DB, _: Principal = OPERATOR):
    cfg = await db.get(RagConfig, config_id) if config_id else await get_active()
    if not cfg:
        raise HTTPException(404, "설정 없음")
    m = await evaluate(cfg.params, use_llm=use_llm, detail=True)
    return {"config_version": cfg.version, "metrics": {k: v for k, v in m.items() if k != "failures"},
            "failures": m.get("failures", [])[:50]}


@rag_router.post("/improve/run", status_code=202)
async def improve_run(db: AsyncSession = DB, p: Principal = OPERATOR):
    running = await db.scalar(select(func.count()).select_from(ImprovementRun).where(ImprovementRun.status == "RUNNING"))
    if running:
        raise HTTPException(409, "이미 실행 중인 개선 작업이 있습니다")
    run = ImprovementRun(requested_by=p.name)
    db.add(run)
    db.add(AuditLog(actor=p.name, action="improve.run", target=None, detail={}))
    await db.commit()
    await get_bus().publish(TOPIC_IMPROVE_REQUESTED, {"run_id": run.id}, key=run.id)
    return {"run_id": run.id, "status": run.status}


@rag_router.get("/improve/runs")
async def improve_runs(db: AsyncSession = DB, limit: int = Query(20, le=100)):
    rows = (await db.scalars(select(ImprovementRun).order_by(ImprovementRun.created_at.desc()).limit(limit))).all()
    return [_run_out(r) for r in rows]


@rag_router.get("/improve/runs/{run_id}")
async def improve_run_get(run_id: str, db: AsyncSession = DB):
    r = await db.get(ImprovementRun, run_id)
    if not r:
        raise HTTPException(404, "실행 없음")
    return _run_out(r)


def _run_out(r: ImprovementRun) -> dict:
    return {"id": r.id, "status": r.status, "baseline": r.baseline, "best": r.best, "iterations": r.iterations,
            "recommendations": r.recommendations, "best_config_id": r.best_config_id, "error": r.error,
            "requested_by": r.requested_by, "created_at": r.created_at, "finished_at": r.finished_at}


@rag_router.get("/rag/configs")
async def rag_configs(db: AsyncSession = DB):
    await get_active()
    rows = (await db.scalars(select(RagConfig).order_by(RagConfig.version.desc()))).all()
    return [{"id": c.id, "version": c.version, "status": c.status, "params": c.params, "metrics": c.metrics,
             "created_by": c.created_by, "created_at": c.created_at} for c in rows]


@rag_router.post("/rag/configs/{config_id}/promote")
async def rag_promote(config_id: str, db: AsyncSession = DB, p: Principal = Depends(require_admin)):
    """개선 루프 후보 설정을 운영(ACTIVE)으로 승격 — 관리자 승인(사람 확인) 필수."""
    try:
        cfg = await promote(config_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    db.add(AuditLog(actor=p.name, action="rag.promote", target=cfg.id, detail={"version": cfg.version}))
    await db.commit()
    return {"id": cfg.id, "version": cfg.version, "status": cfg.status}


# ---------- 수집: 공식 수치(국토교통부 실거래가) ----------
@rag_router.get("/official/summary")
async def official_summary():
    return {**(await official_svc.summary()), "supported_districts": list(LAWD_CODES),
            "groups": {k: len(v) for k, v in GROUPS.items()}}


@rag_router.post("/official/sync", status_code=202)
async def official_sync(body: OfficialSyncIn, db: AsyncSession = DB, p: Principal = OPERATOR):
    from app.config import get_settings

    if not get_settings().data_go_kr_service_key:
        raise HTTPException(409, "DATA_GO_KR_SERVICE_KEY(공공데이터포털 인증키)가 설정되지 않았습니다")
    bad = [d for d in body.districts or [] if d not in LAWD_CODES and d not in GROUPS]
    if bad:
        raise HTTPException(422, f"지원하지 않는 지역: {bad}")
    if body.months and any(not (len(m) == 6 and m.isdigit()) for m in body.months):
        raise HTTPException(422, "months는 YYYYMM 형식이어야 합니다")
    db.add(AuditLog(actor=p.name, action="official.sync", target=None, detail=body.model_dump()))
    await db.commit()
    await get_bus().publish(TOPIC_OFFICIAL_SYNC, body.model_dump(), key="molit")
    return {"queued": True}


@rag_router.get("/official/stats")
async def official_stats(question: str = Query(..., min_length=2)):
    """질문을 공식 질의로 해석한 결과와 통계(답변 근거 확인용)."""
    q = await official_svc.parse_question(question)
    if q is None:
        return {"parsed": None, "stats": None}
    st = await official_svc.stats_for(q)
    return {"parsed": {"district": q.district, "lawd_cds": q.lawd_cds, "umd": q.umd, "apt": q.apt, "area": q.area,
                       "month": q.month}, "stats": st, "evidence": official_svc.evidence_text(q, st) if st else None}
