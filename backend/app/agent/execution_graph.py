"""실행(Execution) 그래프 — 승인된 명세를 실제로 수집·분석·저장·알림한다.

  crawl → extract_dedup → analyze → persist → alert → export → complete
  (어느 노드든 error가 생기면 fail 노드로 분기)
"""
import hashlib
from datetime import UTC, datetime
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select

from app.agent.analysis import analyze_rows
from app.crawler.export import save_export
from app.crawler.extractor import dedup, extract
from app.crawler.fetcher import crawl_pages
from app.crawler.spec import CrawlSpec
from app.db import SessionLocal
from app.infra.bus import TOPIC_ALERT_CREATED, TOPIC_CRAWL_COMPLETED, TOPIC_DOC_ANALYZED, TOPIC_RAG_INDEXED, get_bus
from app.models import Alert, AlertRule, Document, Stakeholder
from app.rag.indexer import assess_and_index
from app.services.alerts import evaluate_rules
from app.services.jobs_state import update_job


class ExecState(TypedDict, total=False):
    job_id: str
    source_id: str | None
    spec: dict[str, Any]
    pages: list[str]
    rows: list[dict]
    new_rows: list[dict]
    analyses: list[dict]
    doc_ids: list[str]
    index_stats: dict
    alert_ids: list[str]
    export_path: str
    error: str | None


def url_hash(row: dict, key: str) -> str:
    basis = row.get(key) or "|".join(f"{k}={v}" for k, v in sorted(row.items()))
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


async def crawl(state: ExecState) -> ExecState:
    spec = CrawlSpec.model_validate(state["spec"])
    job_id = state["job_id"]
    await update_job(job_id, status="RUNNING", progress=5, started_at=datetime.now(UTC))

    async def on_progress(i: int, n: int) -> None:
        await update_job(job_id, progress=5 + int(45 * i / max(n, 1)))

    try:
        return {"pages": await crawl_pages(spec, on_progress)}
    except Exception as e:
        return {"error": f"수집 실패: {type(e).__name__}: {e}"}


async def extract_dedup(state: ExecState) -> ExecState:
    spec = CrawlSpec.model_validate(state["spec"])
    rows: list[dict] = []
    for html in state["pages"]:
        rows.extend(extract(html, spec))
    key = spec.resolved_dedup_key()
    rows = dedup(rows, key)
    hashes = {url_hash(r, key): r for r in rows}
    async with SessionLocal() as db:
        existing: set[str] = set()
        if hashes:
            q = select(Document.url_hash).where(Document.url_hash.in_(list(hashes)))
            existing = set((await db.scalars(q)).all())
    new_rows = [dict(r, _hash=h) for h, r in hashes.items() if h not in existing]
    await update_job(state["job_id"], progress=60, item_count=len(rows), new_count=len(new_rows))
    return {"rows": rows, "new_rows": new_rows}


async def analyze(state: ExecState) -> ExecState:
    spec = CrawlSpec.model_validate(state["spec"])
    async with SessionLocal() as db:
        rules = (await db.scalars(select(AlertRule).where(AlertRule.enabled.is_(True)))).all()
        names = (await db.scalars(select(Stakeholder.name))).all()
    watchlist = sorted({k for r in rules for k in (r.keywords or [])})
    clean = [{k: v for k, v in r.items() if not k.startswith("_")} for r in state["new_rows"]]
    results = await analyze_rows(clean, spec.use_case, watchlist, list(names))
    await update_job(state["job_id"], progress=80)
    return {"analyses": [a.model_dump() for a in results]}


async def persist(state: ExecState) -> ExecState:
    spec = CrawlSpec.model_validate(state["spec"])
    key = spec.resolved_dedup_key()
    ids: list[str] = []
    async with SessionLocal() as db:
        stakeholders = {s.name: s for s in (await db.scalars(select(Stakeholder))).all()}
        for row, a in zip(state["new_rows"], state["analyses"], strict=True):
            fields = {k: v for k, v in row.items() if not k.startswith("_")}
            doc = Document(
                job_id=state["job_id"], source_id=state.get("source_id"), use_case=a["use_case"],
                # 소스에 주제가 지정되면 그 주제를, 아니면 문서별 탐지 결과를 쓴다
                topic=spec.topic if spec.topic != "GENERAL" else a.get("topic", "GENERAL"),
                title=fields.get("title") or fields.get("product") or next(iter(fields.values()), ""),
                url=fields.get(key) if key in ("link", "url", "href") else fields.get("link"),
                url_hash=row["_hash"], fields=fields, summary=a["summary"], sentiment=a["sentiment"],
                sentiment_score=a["sentiment_score"], impact_score=a["impact_score"],
                impact_direction=a["impact_direction"], keywords=a["keywords"], stakeholders=a["stakeholders"],
            )
            db.add(doc)
            for n in a["stakeholders"]:
                if n in stakeholders:
                    stakeholders[n].mention_count += 1
                    stakeholders[n].last_mentioned_at = datetime.now(UTC)
            await db.flush()
            ids.append(doc.id)
        await db.commit()
    bus = get_bus()
    for i in ids:
        await bus.publish(TOPIC_DOC_ANALYZED, {"document_id": i, "job_id": state["job_id"]}, key=i)
    return {"doc_ids": ids}


async def index(state: ExecState) -> ExecState:
    """실시간 RAG 색인: 품질 게이트(격리) → 청킹·임베딩 → 하이브리드 색인. 실패해도 수집 결과는 보존."""
    if not state.get("doc_ids"):
        return {"index_stats": {"processed": 0, "indexed": 0, "quarantined": 0, "chunks": 0}}
    try:
        stats = await assess_and_index(state["doc_ids"])
    except Exception as e:  # 색인 실패는 재색인으로 복구 가능 → 작업 실패로 처리하지 않음
        stats = {"error": f"{type(e).__name__}: {e}"}
    await get_bus().publish(TOPIC_RAG_INDEXED, {"job_id": state["job_id"], **stats}, key=state["job_id"])
    return {"index_stats": stats}


async def alert(state: ExecState) -> ExecState:
    alert_ids: list[str] = []
    async with SessionLocal() as db:
        rules = (await db.scalars(select(AlertRule).where(AlertRule.enabled.is_(True)))).all()
        docs = (await db.scalars(select(Document).where(Document.id.in_(state["doc_ids"])))).all() if state["doc_ids"] else []
        created: list[Alert] = []
        for d in docs:
            for rule, msg in evaluate_rules(d, rules):
                al = Alert(rule_id=rule.id, document_id=d.id, severity=rule.severity, message=msg)
                db.add(al)
                created.append(al)
        await db.commit()
        payloads = [{"alert_id": a.id, "severity": a.severity, "message": a.message, "document_id": a.document_id,
                     "job_id": state["job_id"]} for a in created]
    bus = get_bus()
    for p in payloads:
        alert_ids.append(p["alert_id"])
        await bus.publish(TOPIC_ALERT_CREATED, p, key=p["alert_id"])
    await update_job(state["job_id"], progress=90, alert_count=len(alert_ids))
    return {"alert_ids": alert_ids}


async def export(state: ExecState) -> ExecState:
    spec = CrawlSpec.model_validate(state["spec"])
    cols = [f.name for f in spec.fields]
    path = save_export(state["job_id"], state["rows"], cols, spec.include_timestamp, spec.output_format)
    return {"export_path": path}


async def complete(state: ExecState) -> ExecState:
    await update_job(state["job_id"], status="SUCCEEDED", progress=100, export_path=state.get("export_path"),
                     finished_at=datetime.now(UTC))
    await get_bus().publish(TOPIC_CRAWL_COMPLETED, {
        "job_id": state["job_id"], "items": len(state.get("rows") or []), "new": len(state.get("doc_ids") or []),
        "alerts": len(state.get("alert_ids") or [])}, key=state["job_id"])
    return {}


async def fail(state: ExecState) -> ExecState:
    await update_job(state["job_id"], status="FAILED", error=state.get("error"), finished_at=datetime.now(UTC))
    return {}


def _ok(next_node: str):
    return lambda s: "fail" if s.get("error") else next_node


def build_execution_graph():
    g = StateGraph(ExecState)
    for name, fn in [("crawl", crawl), ("extract_dedup", extract_dedup), ("analyze", analyze), ("persist", persist),
                     ("index", index), ("alert", alert), ("export", export), ("complete", complete), ("fail", fail)]:
        g.add_node(name, fn)
    g.add_edge(START, "crawl")
    g.add_conditional_edges("crawl", _ok("extract_dedup"))
    g.add_edge("extract_dedup", "analyze")
    g.add_edge("analyze", "persist")
    g.add_edge("persist", "index")
    g.add_edge("index", "alert")
    g.add_edge("alert", "export")
    g.add_edge("export", "complete")
    g.add_edge("complete", END)
    g.add_edge("fail", END)
    return g.compile()


execution_graph = build_execution_graph()
