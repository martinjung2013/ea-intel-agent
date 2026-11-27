"""데이터 생성(평가셋) + 평가.

데이터 생성
  - synthetic: 색인 문서에서 자동 생성(LLM 사용 가능 시 문서 근거 Q/A, 아니면 사실 기반 템플릿)
  - feedback : 사용자가 '틀림'으로 정정한 질의(가장 가치가 높은 실패 사례)
  - human    : 전문가가 작성한 골든셋
  문항 유형: lookup(제목 기반), body(본문 문장 기반 — 제목 어휘 누출 없음), numeric(수치), unanswerable(답 없음)
평가 지표(정확성 지표 체계)
  - hit@k: 정답 문서가 상위 k에 포함, MRR: 정답 문서 순위 역수 평균(답 없는 문항 제외)
  - answer_acc: 정답(수치/핵심어) 포함률, grounded_rate: 근거 검증 통과율
  - abstain_acc: 답 없는 질문에 '확인되지 않음'으로 보류한 비율(=1-환각률)
  - accuracy(주 지표) = 0.3·hit@k + 0.15·MRR + 0.3·answer_acc + 0.1·grounded_rate + 0.15·abstain_acc
평가 재현성: 한 번의 평가·개선 실행은 기준 시각(_now)을 고정한다(최신성 가중의 시간 의존 제거).
"""
import random
import re
from datetime import UTC, datetime

from pydantic import BaseModel
from sqlalchemy import select

from app.agent.llm import structured
from app.db import SessionLocal
from app.models import Document, EvalItem, RagChunk
from app.rag.answer_graph import answer
from app.rag.facts import numbers_in
from app.rag.retriever import tokens

PRIMARY = "accuracy"
GEN_SYSTEM = "문서 내용만으로 답할 수 있는 한국어 질문-정답 1~2개를 만드세요. 정답은 문서 표현 그대로 씁니다."


def _core(title: str) -> str:
    t = re.sub(r"\[[^\]]*\]|\([^)]*\)|#\d+|[“”\"'…]", " ", title)
    words = [w for w in t.split() if len(w) > 1][:7]
    return " ".join(words)


def _won_text(won: int) -> str:
    eok, man = divmod(won // 10_000, 10_000)
    return (f"{eok}억" if eok else "") + (f" {man:,}만" if man else "") + "원"


# 답이 없는 질문(코퍼스에 없는 가상의 단지·제도) — 환각 측정용
UNANSWERABLE = [
    "가람누리 신도시 7단계 사전청약 분양가는?", "한빛시티 3블록 전세 보증금 상한은?",
    "울릉도 해상 아파트 단지의 평당 매매가는?", "2031년 시행 예정인 주택 우주세 세율은?",
    "솔빛마을 재건축 조합의 분담금은 얼마인가요?", "달빛로 리츠 상장 첫날 공모가는?",
]


def _body_question(text: str, rnd: random.Random) -> str | None:
    """요약/본문 문장의 핵심어 3~4개로 질문 생성(제목과 다른 어휘 → 검색 난이도↑)."""
    words = [w for w in re.findall(r"[가-힣]{2,}", text) if len(w) >= 2]
    words = list(dict.fromkeys(w for w in words if w not in ("있다", "했다", "밝혔다", "이번", "통해", "위해", "대한")))
    if len(words) < 6:
        return None
    pick = rnd.sample(words[:20], k=min(4, len(words[:20])))
    return " ".join(pick) + " 관련 내용은?"


class GenQA(BaseModel):
    question: str
    answer: str


class GenBatch(BaseModel):
    items: list[GenQA]


async def generate_items(n: int = 30, seed: int = 7) -> dict:
    async with SessionLocal() as db:
        docs = list((await db.scalars(select(Document).where(Document.dq_status.in_(("ACCEPTED", "RELEASED")))
                                      .order_by(Document.collected_at.desc()).limit(500))).all())
        existing = set((await db.scalars(select(EvalItem.question))).all())
    rnd = random.Random(seed)
    rnd.shuffle(docs)
    new: list[EvalItem] = []
    for d in docs:
        if len(new) >= n:
            break
        core = _core(d.title)
        if len(core) < 4:
            continue
        cands: list[EvalItem] = []
        llm = await structured(GenBatch, GEN_SYSTEM,
                               f"제목: {d.title}\n요약: {d.summary or ''}\n필드: {d.fields}")
        if llm:
            cands += [EvalItem(question=q.question, expected_answer=q.answer, expected_doc_id=d.id, kind="lookup")
                      for q in llm.items[:2]]
        else:
            cands.append(EvalItem(question=f"{core} 관련 내용을 알려줘", expected_answer=core,
                                  expected_doc_id=d.id, kind="lookup"))
            lead = " ".join(str(v) for k, v in (d.fields or {}).items() if k not in ("title", "link", "url") and v)
            bq = _body_question(lead, rnd) if lead else None
            if bq:
                cands.append(EvalItem(question=bq, expected_answer=core, expected_doc_id=d.id, kind="body"))
            f = d.facts or {}
            if f.get("prices_won"):
                cands.append(EvalItem(question=f"{core} 기사에서 언급된 가격은?",
                                      expected_answer=_won_text(f["prices_won"][0]), expected_doc_id=d.id, kind="numeric"))
            if f.get("rates_pct"):
                cands.append(EvalItem(question=f"{core}에서 언급된 비율(%)은?",
                                      expected_answer=f"{f['rates_pct'][0]:g}%", expected_doc_id=d.id, kind="numeric"))
        for c in cands:
            if c.question not in existing:
                existing.add(c.question)
                new.append(c)
    new += await _official_items(existing)
    for q in UNANSWERABLE:
        if q not in existing:
            existing.add(q)
            new.append(EvalItem(question=q, expected_answer="확인되지 않습니다", kind="unanswerable"))
    async with SessionLocal() as db:
        db.add_all(new)
        await db.commit()
    from app.config import get_settings

    return {"created": len(new), "method": "llm" if get_settings().llm_enabled else "template"}


async def _official_items(existing: set[str], limit: int = 12) -> list[EvalItem]:
    """공식 실거래 데이터로 수치 문항 생성: '서울 강남구 2026년 10월 아파트 매매 중위가격은?' → 해당 월 중위값.
    정답은 원천 거래 목록에서 직접 계산(답변 경로의 통계 함수와 독립)."""
    import statistics

    from app.models import OfficialTrade
    from app.official.regions import CODE_TO_NAME
    from app.official.service import format_won

    async with SessionLocal() as db:
        rows = (await db.scalars(select(OfficialTrade).where(OfficialTrade.cancelled.is_(False)))).all()
    groups: dict[tuple[str, int, int], list[int]] = {}
    for r in rows:
        groups.setdefault((r.lawd_cd, r.deal_date.year, r.deal_date.month), []).append(r.price_won)
    out = []
    for (code, y, m), prices in sorted(groups.items()):
        if len(prices) < 3 or code not in CODE_TO_NAME or len(out) >= limit:
            continue
        q = f"{CODE_TO_NAME[code]} {y}년 {m}월 아파트 매매 중위가격은?"
        if q in existing:
            continue
        existing.add(q)
        out.append(EvalItem(question=q, expected_answer=format_won(int(statistics.median(prices))),
                            kind="numeric", origin="official"))
    return out


def answer_correct(item: EvalItem, ans: str) -> bool:
    if item.kind == "unanswerable":
        return "확인되지 않습니다" in ans
    if item.kind == "numeric":
        exp = numbers_in(item.expected_answer)
        return bool(exp) and exp <= numbers_in(ans)
    exp = set(tokens(item.expected_answer))
    return len(exp & set(tokens(ans))) / (len(exp) or 1) >= 0.5


async def load_pool() -> list[RagChunk]:
    async with SessionLocal() as db:
        return list((await db.scalars(select(RagChunk))).all())


async def evaluate(params: dict, items: list[EvalItem] | None = None, pool: list[RagChunk] | None = None,
                   use_llm: bool = False, detail: bool = False) -> dict:
    """use_llm=False: 개선 루프용(추출형 답변, 비용 0·결정적). 운영 점검 시 use_llm=True로 실제 답변 품질 측정."""
    if items is None:
        async with SessionLocal() as db:
            items = list((await db.scalars(select(EvalItem).where(EvalItem.active.is_(True)))).all())
    if pool is None:
        pool = await load_pool()
    if not items:
        return {"n": 0, PRIMARY: 0.0, "hit_at_k": 0.0, "mrr": 0.0, "answer_acc": 0.0, "grounded_rate": 0.0,
                "abstain_acc": 0.0}
    if "_now" not in params:
        params = {**params, "_now": datetime.now(UTC).isoformat()}
    hit = mrr = acc = grd = 0.0
    n_ans = n_un = un_ok = 0
    failures = []
    for it in items:
        r = await answer(it.question, params, use_llm=use_llm, pool=pool)
        if it.kind == "unanswerable":
            n_un += 1
            ok = answer_correct(it, r["answer"])
            un_ok += 1 if ok else 0
            if detail and not ok:
                failures.append({"item_id": it.id, "question": it.question, "expected_doc_id": None, "retrieved": [],
                                 "rank": 0, "answer_ok": False, "kind": it.kind})
            continue
        n_ans += 1
        ids = [c["document_id"] for c in r["citations"]]
        rank = ids.index(it.expected_doc_id) + 1 if it.expected_doc_id in ids else 0
        ok = answer_correct(it, r["answer"])
        hit += 1 if (rank or not it.expected_doc_id) else 0
        mrr += 1 / rank if rank else 0
        acc += 1 if ok else 0
        grd += 1 if r["grounded"] else 0
        if detail and (not rank or not ok):
            failures.append({"item_id": it.id, "question": it.question, "expected_doc_id": it.expected_doc_id,
                             "retrieved": ids, "rank": rank, "answer_ok": ok, "kind": it.kind})
    d = max(n_ans, 1)
    m = {"n": len(items), "n_unanswerable": n_un, "hit_at_k": round(hit / d, 4), "mrr": round(mrr / d, 4),
         "answer_acc": round(acc / d, 4), "grounded_rate": round(grd / d, 4),
         "abstain_acc": round(un_ok / n_un, 4) if n_un else 1.0}
    m[PRIMARY] = round(0.3 * m["hit_at_k"] + 0.15 * m["mrr"] + 0.3 * m["answer_acc"] + 0.1 * m["grounded_rate"]
                       + 0.15 * m["abstain_acc"], 4)
    if detail:
        m["failures"] = failures
    return m
