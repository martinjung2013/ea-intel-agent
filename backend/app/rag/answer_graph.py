"""근거 기반 답변 그래프(LangGraph) — 질의 단위의 재귀 개선.

  official → retrieve → generate → verify ─┬─(근거 충분)→ finalize
                                            └─(근거 부족, 시도<2)→ broaden → retrieve …

- official: 가격 질문 + 지역 인식 시 국토교통부 실거래 통계를 [1]번 근거로 확보(수치의 1순위 근거)
  → 수치 문장은 공식 통계로 결정적으로 작성하고, 기사는 보조 맥락·교차검증(범위 이탈 수치 표시)에만 쓴다

- generate: Claude(구조화 출력, 문맥 밖 지식 금지, [n] 인용) / LLM 미설정 시 추출형(문장 선택) 답변
- verify: ① 답변 수치(가격·비율·면적)가 인용 근거에 존재 ② 문장별 근거 어휘 지지율 → 미지지 문장 목록
"""
import re
import time
from datetime import UTC, datetime
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from app.agent.llm import structured
from app.official.service import SOURCE_URL, answer_sentence, evidence_text, format_won, parse_question, stats_for
from app.rag.boundary import DATA_CLASSIFICATION, UNTRUSTED_FIELDS
from app.rag.facts import extract_facts, numbers_in
from app.rag.retriever import SYNONYMS, Hit, hybrid_search, tokens

ANSWER_SYSTEM = """당신은 부동산 정보 분석가입니다. 아래 [근거]에 있는 내용만으로 한국어로 답합니다.
- 근거에 없는 사실·수치·전망을 추가하지 않습니다. 근거가 부족하면 "제공된 자료로는 확인되지 않습니다"라고 답합니다.
- 문장마다 사용한 근거 번호를 [1]처럼 붙입니다. 수치는 근거의 표기를 그대로 씁니다.
- 3~5문장으로 간결하게 답합니다."""


class LlmAnswer(BaseModel):
    answer: str
    used: list[int]


class AnswerState(TypedDict, total=False):
    question: str
    topic: str | None
    region: str | None
    params: dict[str, Any]
    attempt: int
    hits: list[Hit]
    answer: str
    used: list[int]
    grounded: bool
    unsupported: list[str]
    support: float
    use_llm: bool
    pool: Any  # 평가 루프용 메모리 청크(없으면 DB 검색)
    relevance: float
    official: dict | None       # {"text", "sentence", "stats", "scope"} — 공식 수치 근거
    official_missing: str | None  # 가격 질문이나 공식 자료 없음(범위 라벨)


_PARTICLE = re.compile(r"(은|는|이|가|을|를|의|에|에서|으로|로|와|과|도|만|이란|란|관련)$")
_QSTOP = {"무엇", "어떻게", "얼마", "얼마인가요", "인가요", "알려줘", "알려", "주세요", "내용", "내용은", "소식", "최근", "관련",
          "대해", "있나요", "어디", "언제", "발표", "기사", "언급된"}


def content_words(q: str) -> list[str]:
    out = []
    for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", q):
        w = _PARTICLE.sub("", w)
        if len(w) >= 2 and w not in _QSTOP:
            out.append(w)
    return list(dict.fromkeys(out))


def relevance(question: str, hits: list[Hit]) -> float:
    """질문 핵심어가 상위 근거에 실제로 등장하는 비율(동의어 포함). 근거성(grounding)과 별개인 '질문 적합성' 지표."""
    words = content_words(question)
    if not words or not hits:
        return 0.0
    ctx = " ".join(h.text for h in hits[:3])
    found = sum(1 for w in words if w in ctx or any(s in ctx for s in SYNONYMS.get(w, [])))
    return found / len(words)


def _sentences(t: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?다요])\s+|\n+", t) if len(s.strip()) > 3]


OFFICIAL_DOC = "official:molit_apt_trade"


def _short_name(district: str) -> str:
    """교차검증용 기사 매칭 키: '서울 강남구'→'강남', '경기 수원시 장안구'→'장안', '서울'→'서울'."""
    last = district.split(" ")[-1]
    return last[:-1] if len(last) >= 3 and last[-1] in "시군구" else last


async def official(state: AnswerState) -> AnswerState:
    """수치 질문이면 공식 실거래 통계를 먼저 확보한다(기사 문장보다 우선하는 근거)."""
    if not state["params"].get("use_official", True):
        return {"official": None, "official_missing": None}
    q = await parse_question(state["question"])
    if q is None:
        return {"official": None, "official_missing": None}
    st = await stats_for(q)
    if not st:
        from app.official.service import scope_label

        return {"official": None, "official_missing": scope_label(q)}
    return {"official": {"text": evidence_text(q, st), "sentence": answer_sentence(q, st), "stats": st,
                         "short": _short_name(q.district)}, "official_missing": None}


async def retrieve(state: AnswerState) -> AnswerState:
    hits = await hybrid_search(state["question"], state["params"], state.get("topic"), state.get("region"),
                               pool=state.get("pool"))
    off = state.get("official")
    if off:  # 공식 근거를 [1]번으로 고정
        hits = [Hit("official", OFFICIAL_DOC, off["text"], 1.0, title="국토교통부 아파트 매매 실거래가(공식)",
                    url=SOURCE_URL, collected_at=datetime.now(UTC), quality=1.0)] + hits
    return {"hits": hits}


def official_answer(question: str, off: dict, hits: list[Hit]) -> tuple[str, list[int]]:
    """공식 통계 문장 + (관련 있으면) 기사 맥락 + 기사 수치 교차검증 메모."""
    parts, used = [f"{off['sentence']} [1]"], [1]
    st = off["stats"]
    lo, hi = st["min"] * 0.8, st["max"] * 1.2
    for i, h in enumerate(hits[1:4], start=2):
        if off["short"] not in h.text:
            continue
        for p in extract_facts(h.text)["prices_won"]:
            if p >= 100_000_000 and not lo <= p <= hi:  # 1억 미만(대출액·분담금 등)은 비교 대상 아님
                parts.append(f"참고로 기사 [{i}]의 {format_won(p)}은(는) 공식 실거래 범위({format_won(st['min'])}~"
                             f"{format_won(st['max'])})를 벗어나 공식 수치를 우선했습니다. [{i}] [1]")
                used += [i]
                break
    ctx, ctx_used = extractive(question, hits[1:], max_sent=1)
    if ctx_used and ABSTAIN not in ctx:
        renum = re.sub(r"\[(\d+)\]", lambda m: f"[{int(m.group(1)) + 1}]", ctx)
        parts.append(renum)
        used += [u + 1 for u in ctx_used]
    return " ".join(parts), sorted(set(used))


def extractive(question: str, hits: list[Hit], max_sent: int = 3) -> tuple[str, list[int]]:
    q = set(tokens(question))
    cands = []
    for i, h in enumerate(hits[:3], start=1):
        for s in _sentences(re.sub(r"^\[[^\]]*\]\s*", "", h.text)):
            overlap = len(q & set(tokens(s))) / (len(q) or 1)
            cands.append((overlap + 0.01 * (4 - i), i, s))
    cands.sort(key=lambda x: -x[0])
    picked = [c for c in cands if c[0] > 0.05][:max_sent]
    if not picked:
        return "제공된 자료로는 확인되지 않습니다.", []
    return " ".join(f"{s} [{i}]" for _, i, s in picked), sorted({i for _, i, _ in picked})


MIN_RELEVANCE = 0.5


async def generate(state: AnswerState) -> AnswerState:
    hits = state["hits"]
    if state.get("official") and hits and hits[0].document_id == OFFICIAL_DOC:
        ans, used = official_answer(state["question"], state["official"], hits)
        return {"answer": ans, "used": used, "relevance": 1.0}
    rel = relevance(state["question"], hits)
    if not hits or rel < float(state["params"].get("min_relevance", MIN_RELEVANCE)):
        # 질문 핵심어가 근거에 절반 미만 → 관련 없는 근거로 답하지 않고 보류(오답·환각 방지)
        return {"answer": "제공된 자료로는 확인되지 않습니다.", "used": [], "relevance": rel}
    if state.get("use_llm", True):
        ctx = "\n".join(f"[{i}] {h.title} ({(h.collected_at or '')!s:.10})\n{h.text}" for i, h in enumerate(hits, 1))
        res = await structured(LlmAnswer, ANSWER_SYSTEM, f"[근거]\n{ctx}\n\n[질문]\n{state['question']}")
        if res:
            return {"answer": res.answer, "used": [u for u in res.used if 1 <= u <= len(hits)], "relevance": rel}
    ans, used = extractive(state["question"], hits)
    return {"answer": ans, "used": used, "relevance": rel}


def verify_grounding(answer: str, hits: list[Hit], used: list[int]) -> tuple[bool, list[str], float]:
    if not hits:
        return False, [], 0.0
    if "확인되지 않습니다" in answer:  # 정직한 답변 보류: 환각은 아니므로 근거성 위반 아님
        return True, [], 1.0
    cited = [hits[i - 1] for i in (used or range(1, len(hits) + 1)) if 1 <= i <= len(hits)]
    ctx = " ".join(h.text for h in cited)
    ctx_nums, ctx_toks = numbers_in(ctx), set(tokens(ctx))
    unsupported: list[str] = []
    sents = _sentences(re.sub(r"\[\d+\]", "", answer))
    supported = 0
    for s in sents:
        nums = numbers_in(s)
        st = set(tokens(s))
        lex = len(st & ctx_toks) / (len(st) or 1)
        if (nums and not nums <= ctx_nums) or lex < 0.35:
            unsupported.append(s)
        else:
            supported += 1
    support = supported / (len(sents) or 1)
    return support >= 0.8 and not any(numbers_in(u) - ctx_nums for u in unsupported), unsupported, support


async def verify(state: AnswerState) -> AnswerState:
    g, u, sup = verify_grounding(state["answer"], state.get("hits", []), state.get("used", []))
    return {"grounded": g, "unsupported": u, "support": sup, "attempt": state.get("attempt", 0) + 1}


ABSTAIN = "확인되지 않습니다"
# flow 재귀 루프 상한(질의 1건당 검색→생성→검증 반복 최대 횟수). CLAUDE.md·hermes/AGENTS.md 규칙과 동일하게 유지
FLOW_LOOP_MAX = 3


def route(state: AnswerState) -> str:
    if state.get("attempt", 0) >= FLOW_LOOP_MAX or not state.get("hits"):
        return "finalize"
    if state.get("grounded") and ABSTAIN not in state.get("answer", ""):
        return "finalize"
    return "broaden"  # 근거 부족 또는 답변 보류 → 검색 확대 후 재시도(최대 FLOW_LOOP_MAX회까지)


async def broaden(state: AnswerState) -> AnswerState:
    """근거 부족 시 검색을 넓혀 재시도: 후보·top_k 확대, 키워드 비중↑, 지역 필터 해제."""
    p = dict(state["params"])
    p["top_k"] = int(p.get("top_k", 5)) + 3
    p["candidate_k"] = int(p.get("candidate_k", 30)) * 2
    p["alpha"] = max(0.0, float(p.get("alpha", 0.5)) - 0.2)
    p["query_expansion"] = True
    return {"params": p, "region": None}


async def finalize(state: AnswerState) -> AnswerState:
    if not state.get("grounded") and state.get("hits"):
        keep = [s for s in _sentences(state["answer"]) if re.sub(r"\[\d+\]", "", s).strip() not in
                {u.strip() for u in state.get("unsupported", [])}]
        note = "※ 일부 내용은 근거로 확인되지 않아 제외했습니다."
        return {"answer": (" ".join(keep) + "\n" + note).strip() if keep else "제공된 자료로는 확인되지 않습니다."}
    return {}


def build_answer_graph():
    g = StateGraph(AnswerState)
    for name, fn in [("official", official), ("retrieve", retrieve), ("generate", generate), ("verify", verify),
                     ("broaden", broaden), ("finalize", finalize)]:
        g.add_node(name, fn)
    g.add_edge(START, "official")
    g.add_edge("official", "retrieve")
    g.add_edge("retrieve", "generate")
    g.add_edge("generate", "verify")
    g.add_conditional_edges("verify", route)
    g.add_edge("broaden", "retrieve")
    g.add_edge("finalize", END)
    return g.compile()


answer_graph = build_answer_graph()


async def answer(question: str, params: dict, topic: str | None = None, region: str | None = None,
                 use_llm: bool = True, pool=None) -> dict:
    t0 = time.perf_counter()
    # recursion_limit: 노드 실행 수 기준 안전장치(official+retrieve·generate·verify·broaden × 상한 + finalize)
    st = await answer_graph.ainvoke({"question": question, "params": params, "topic": topic, "region": region,
                                     "use_llm": use_llm, "pool": pool, "attempt": 0},
                                    {"recursion_limit": 2 + 4 * FLOW_LOOP_MAX + 2})
    hits: list[Hit] = st.get("hits", [])
    top = hits[0].score if hits else 0.0
    conf = 0.0 if ABSTAIN in st.get("answer", "") else round(
        min(1.0, (st.get("support") or 0) * (st.get("relevance") or 0) * (0.5 + min(top * 30, 0.5))), 3)
    text = st.get("answer", "")
    if st.get("official_missing"):
        # 가격 질문인데 공식 자료가 없으면 기사 수치로 답하지 않고 보류한다(수치는 공식 원천만, DEC-42 결정 2).
        # 근거 후보(citations)는 그대로 돌려줘 사용자가 직접 확인하게 한다.
        text = (f"제공된 자료로는 {ABSTAIN}. {st['official_missing']}의 공식 실거래 자료가 아직 없어 "
                "기사 수치로는 가격을 답하지 않습니다.")
        conf = 0.0
    return {
        "answer": text,
        "official_used": bool(st.get("official")),
        "grounded": bool(st.get("grounded")),
        "unsupported": st.get("unsupported", []),
        "confidence": conf,
        "attempts": st.get("attempt", 1),
        "relevance": round(st.get("relevance") or 0.0, 3),
        "abstained": ABSTAIN in text,
        "citations": [{"n": i, "document_id": h.document_id, "title": h.title, "url": h.url,
                       "snippet": h.text[:240], "score": round(h.score, 5),
                       "collected_at": h.collected_at.isoformat() if h.collected_at else None,
                       "quality": h.quality} for i, h in enumerate(hits, 1)],
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "data_classification": DATA_CLASSIFICATION,
        "untrusted_fields": list(UNTRUSTED_FIELDS),
    }
