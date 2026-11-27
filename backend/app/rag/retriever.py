"""하이브리드 검색 = 밀집(벡터) + 희소(BM25 키워드) → RRF 융합 → 최신성·품질 가중.

- 밀집: PostgreSQL pgvector HNSW(코사인). pgvector 미사용 환경은 애플리케이션 메모리 코사인.
- 희소: 한국어 어절 + 음절 2-gram 토큰 BM25. PostgreSQL은 pg_trgm 인덱스를 쓰는 ILIKE로 후보를 좁힌 뒤 계산.
- 융합: score = α/(k+rank_dense) + (1-α)/(k+rank_sparse), 이후 × (1 + w_f·최신성 + w_q·품질)
- 질의 확장: 부동산 동의어 사전(예: 주담대↔주택담보대출)
"""
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select, text

from app.db import PGVECTOR, SessionLocal, engine
from app.models import Document, RagChunk
from app.rag.embedding import cosine, get_embedder

SYNONYMS: dict[str, list[str]] = {
    "주담대": ["주택담보대출"], "주택담보대출": ["주담대"],
    "종부세": ["종합부동산세"], "종합부동산세": ["종부세"],
    "집값": ["아파트 가격", "주택 가격"], "아파트값": ["아파트 가격"],
    "전셋값": ["전세 가격"], "전세값": ["전세 가격"], "매매가": ["매매 가격"],
    "재초환": ["재건축초과이익환수"], "토허제": ["토지거래허가"], "분상제": ["분양가상한제"],
}
_STOP = {"관련", "대해", "알려줘", "알려", "주세요", "무엇", "어떻게", "최근", "소식", "기사", "언급된", "있나요",
         "은", "는", "이", "가"}


def tokens(s: str) -> list[str]:
    words = [w for w in re.findall(r"[가-힣A-Za-z0-9.%]+", s.lower()) if w not in _STOP]
    out = list(words)
    for w in words:
        if len(w) >= 2 and re.search(r"[가-힣]", w):
            out += [w[i:i + 2] for i in range(len(w) - 1)]
    return out


def expand(q: str) -> str:
    extra = [s for k, vs in SYNONYMS.items() if k in q for s in vs]
    return q + (" " + " ".join(extra) if extra else "")


@dataclass
class Hit:
    chunk_id: str
    document_id: str
    text: str
    score: float
    dense_rank: int | None = None
    sparse_rank: int | None = None
    title: str = ""
    url: str | None = None
    collected_at: datetime | None = None
    quality: float = 0.0
    regions: list = field(default_factory=list)


async def _load_chunks(topic: str | None) -> list[RagChunk]:
    async with SessionLocal() as db:
        q = select(RagChunk)
        if topic:
            q = q.where(RagChunk.topic == topic)
        return list((await db.scalars(q)).all())


async def _dense(qvec: list[float], k: int, topic: str | None, pool: list[RagChunk] | None) -> list[tuple[str, float]]:
    if pool is None:  # PostgreSQL + pgvector
        lit = "[" + ",".join(f"{x:.6f}" for x in qvec) + "]"
        sql = ("SELECT id, 1 - (embedding_vec <=> CAST(:q AS vector)) AS sim FROM rag_chunks "
               "WHERE embedding_vec IS NOT NULL" + (" AND topic = :topic" if topic else "") +
               " ORDER BY embedding_vec <=> CAST(:q AS vector) LIMIT :k")
        async with engine.connect() as conn:
            rows = (await conn.execute(text(sql), {"q": lit, "k": k, **({"topic": topic} if topic else {})})).all()
        return [(r[0], float(r[1])) for r in rows]
    scored = [(c.id, cosine(qvec, c.embedding)) for c in pool or [] if c.embedding]
    return sorted(scored, key=lambda x: -x[1])[:k]


def _bm25(q_toks: list[str], docs: list[RagChunk], k: int) -> list[tuple[str, float]]:
    if not docs or not q_toks:
        return []
    tok_docs = [(c.id, Counter(tokens(c.text))) for c in docs]
    n = len(tok_docs)
    avgdl = sum(sum(t.values()) for _, t in tok_docs) / n or 1.0
    df = Counter(term for _, t in tok_docs for term in set(t))
    qset = set(q_toks)
    out = []
    for cid, tf in tok_docs:
        dl = sum(tf.values())
        s = 0.0
        for term in qset:
            if term in tf:
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                s += idf * tf[term] * 2.2 / (tf[term] + 1.2 * (0.25 + 0.75 * dl / avgdl))
        if s > 0:
            out.append((cid, s))
    return sorted(out, key=lambda x: -x[1])[:k]


async def _sparse(q: str, k: int, topic: str | None, pool: list[RagChunk] | None) -> list[tuple[str, float]]:
    q_toks = tokens(q)
    if pool is None:  # PostgreSQL: trigram 인덱스로 후보 축소
        words = sorted({w for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", q) if w not in _STOP}, key=len, reverse=True)[:8]
        if not words:
            return []
        async with SessionLocal() as db:
            cond = text("(" + " OR ".join(f"text ILIKE :w{i}" for i in range(len(words))) + ")")
            stmt = select(RagChunk).where(cond).limit(1000)
            if topic:
                stmt = stmt.where(RagChunk.topic == topic)
            cands = list((await db.scalars(stmt, {f"w{i}": f"%{w}%" for i, w in enumerate(words)})).all())
        return _bm25(q_toks, cands, k)
    return _bm25(q_toks, pool, k)


def freshness(dt: datetime | None, half_life_days: float, now: str | None = None) -> float:
    """now(ISO)를 주면 그 시각 기준(평가 재현성), 없으면 현재 시각."""
    if dt is None:
        return 0.0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    ref = datetime.fromisoformat(now) if now else datetime.now(UTC)
    age = max((ref - dt).total_seconds() / 86400, 0)
    return 0.5 ** (age / max(half_life_days, 1))


async def hybrid_search(question: str, params: dict, topic: str | None = None, region: str | None = None,
                        pool: list[RagChunk] | None = None) -> list[Hit]:
    """pool을 주면(평가 루프) DB 재조회 없이 메모리에서 계산한다."""
    use_pg = PGVECTOR["enabled"] and engine.dialect.name == "postgresql" and pool is None
    if pool is None and not use_pg:
        pool = await _load_chunks(topic)
    q = expand(question) if params.get("query_expansion", True) else question
    qvec = (await get_embedder().embed([q]))[0]
    ck = int(params.get("candidate_k", 30))
    dense = await _dense(qvec, ck, topic, pool)
    sparse = await _sparse(q, ck, topic, None if use_pg else pool)
    k, alpha = float(params.get("rrf_k", 60)), float(params.get("alpha", 0.5))
    fused: dict[str, float] = {}
    rd = {cid: i + 1 for i, (cid, _) in enumerate(dense)}
    rs = {cid: i + 1 for i, (cid, _) in enumerate(sparse)}
    for cid in set(rd) | set(rs):
        fused[cid] = (alpha / (k + rd[cid]) if cid in rd else 0) + ((1 - alpha) / (k + rs[cid]) if cid in rs else 0)
    if not fused:
        return []
    by_id = {c.id: c for c in pool} if pool is not None else {}
    missing = [cid for cid in fused if cid not in by_id]
    if missing:
        async with SessionLocal() as db:
            for c in (await db.scalars(select(RagChunk).where(RagChunk.id.in_(missing)))).all():
                by_id[c.id] = c
    hits: list[Hit] = []
    for cid, base in fused.items():
        c = by_id.get(cid)
        if c is None or (region and region not in (c.regions or [])):
            continue
        boost = 1 + float(params.get("freshness_weight", 0.1)) * freshness(c.collected_at, params.get("half_life_days", 30),
                                                                           params.get("_now")) \
            + float(params.get("quality_weight", 0.1)) * (c.quality_score or 0)
        hits.append(Hit(cid, c.document_id, c.text, base * boost, rd.get(cid), rs.get(cid),
                        collected_at=c.collected_at, quality=c.quality_score, regions=c.regions or []))
    hits.sort(key=lambda h: -h.score)
    # 문서당 최상위 청크 1개(다양성)
    seen, top = set(), []
    for h in hits:
        if h.document_id in seen:
            continue
        seen.add(h.document_id)
        top.append(h)
        if len(top) >= int(params.get("top_k", 5)):
            break
    if top:
        async with SessionLocal() as db:
            docs = {d.id: d for d in (await db.scalars(select(Document).where(
                Document.id.in_([h.document_id for h in top])))).all()}
        for h in top:
            d = docs.get(h.document_id)
            if d:
                h.title, h.url = d.title, d.url
    return top
