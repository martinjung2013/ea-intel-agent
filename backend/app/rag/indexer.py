"""실시간 색인: 문서 저장 직후 품질 게이트 → 청킹 → 임베딩 → 청크 저장(pgvector 동기화)."""
import logging
from datetime import UTC, datetime

from sqlalchemy import delete, select, text

from app.config import get_settings
from app.db import PGVECTOR, SessionLocal, engine
from app.models import Document, RagChunk
from app.rag.chunking import doc_text, make_chunks
from app.rag.config_service import get_active
from app.rag.embedding import get_embedder
from app.rag.facts import extract_facts
from app.rag.quality import assess

log = logging.getLogger(__name__)
INDEXABLE = ("ACCEPTED", "RELEASED")


async def assess_and_index(doc_ids: list[str] | None = None, reassess: bool = True) -> dict:
    """doc_ids=None이면 전체(재색인). 반환: 처리·색인·격리 건수."""
    s = get_settings()
    params = (await get_active()).params
    embedder = get_embedder()
    stats = {"processed": 0, "indexed": 0, "quarantined": 0, "chunks": 0}
    async with SessionLocal() as db:
        q = select(Document).order_by(Document.collected_at)
        if doc_ids is not None:
            q = q.where(Document.id.in_(doc_ids))
        docs = list((await db.scalars(q)).all())
        # 근사 중복 비교 대상: 이미 색인된 문서의 SimHash(자기 자신 제외)
        known = {d.id: d.simhash for d in (await db.scalars(
            select(Document).where(Document.dq_status.in_(INDEXABLE), Document.simhash.is_not(None)))).all()}
        for d in docs:
            stats["processed"] += 1
            body = doc_text(d.title, d.fields or {}, d.summary)
            d.facts = extract_facts(body)
            if reassess and d.dq_status != "RELEASED":
                others = [h for i, h in known.items() if i != d.id]
                r = assess(d.title, d.url, body, d.facts, others, min_quality=s.dq_min_quality)
                d.quality_score, d.quality_flags, d.dq_status, d.simhash = r["score"], r["flags"], r["status"], r["simhash"]
            await db.execute(delete(RagChunk).where(RagChunk.document_id == d.id))
            if d.dq_status not in INDEXABLE:
                stats["quarantined"] += 1
                d.indexed_at = None
                continue
            known[d.id] = d.simhash
            texts = make_chunks(d.title, d.fields or {}, d.summary, params["chunk_size"], params["chunk_overlap"])
            vecs = await embedder.embed(texts)
            for i, (t, v) in enumerate(zip(texts, vecs, strict=True)):
                db.add(RagChunk(document_id=d.id, seq=i, text=t, embedding=v, embed_model=embedder.name,
                                topic=d.topic or "GENERAL", regions=d.facts.get("regions", []),
                                quality_score=d.quality_score, collected_at=d.collected_at))
            d.indexed_at = datetime.now(UTC)
            stats["indexed"] += 1
            stats["chunks"] += len(texts)
        await db.commit()
    if PGVECTOR["enabled"] and engine.dialect.name == "postgresql":
        await _sync_vectors(doc_ids)
    return stats


async def _sync_vectors(doc_ids: list[str] | None) -> None:
    """JSON 임베딩 → pgvector 컬럼 동기화(서버측 캐스팅)."""
    where = "WHERE embedding_vec IS NULL"
    params: dict = {}
    if doc_ids:
        where += " AND document_id = ANY(:ids)"
        params["ids"] = doc_ids
    async with engine.begin() as conn:
        await conn.execute(text(f"UPDATE rag_chunks SET embedding_vec = CAST(embedding::text AS vector) {where}"), params)
