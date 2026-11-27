"""문서 분석: Use Case 분류, 감성, 영향도, 키워드, 이해관계자 언급.

LLM(Claude) 우선, 실패·미설정 시 한국어 사전 기반 규칙 엔진으로 폴백한다.
규칙 엔진은 오프라인 테스트와 장애 시 최소 기능 보장(Graceful degradation)을 위해 유지한다.
"""
import json
from typing import Literal

from pydantic import BaseModel, Field

from app.agent.llm import structured
from app.agent.prompts import ANALYZE_SYSTEM

LEXICON: dict[str, list[str]] = {
    "POLICY": ["법안", "입법", "입법예고", "규제", "개정안", "시행령", "시행규칙", "국회", "상임위", "발의", "고시",
               "행정예고", "정책", "부처", "위원회", "가이드라인", "의결", "공정위", "금융위", "과징금"],
    "GEO_RISK": ["관세", "무역", "공급망", "제재", "지정학", "환율", "금리", "미중", "미·중", "분쟁", "수출규제",
                 "전쟁", "인플레이션", "실사법", "CBAM", "IRA", "보조금", "리쇼어링", "봉쇄", "유가"],
    "STAKEHOLDER": ["의원", "장관", "위원장", "차관", "시민단체", "교수", "연구원", "간담회", "토론회", "발언",
                    "대표발의", "청문회", "협회", "노조"],
}
# 주제(Topic) 사전 — 부동산: 정책(대출·세제·공급)과 시장(가격·거래·임대차) 신호를 함께 잡는다
TOPIC_LEXICON: dict[str, list[str]] = {
    "REAL_ESTATE": ["부동산", "아파트", "주택", "분양", "청약", "전세", "월세", "임대차", "재건축", "재개발", "집값",
                    "주담대", "주택담보대출", "LTV", "DSR", "종부세", "종합부동산세", "양도세", "취득세", "공시가격",
                    "토지거래허가", "분양가상한제", "PF", "미분양", "공공주택", "임대주택", "리츠"],
}


def detect_topic(text: str) -> str:
    """사전 적중 2개 이상(또는 '부동산' 직접 언급)일 때 해당 주제로 판정. 기본 GENERAL."""
    best, hits = "GENERAL", 0
    for topic, words in TOPIC_LEXICON.items():
        n = sum(1 for w in words if w in text)
        if n > hits and (n >= 2 or "부동산" in text):
            best, hits = topic, n
    return best


POSITIVE = ["성장", "호조", "상승", "협력", "지원", "완화", "개선", "수혜", "확대", "기대", "호평", "흑자", "합의",
            "승인", "타결", "최대", "회복", "혁신", "투자 유치", "수상"]
NEGATIVE = ["위기", "하락", "강화", "제재", "논란", "비판", "우려", "리콜", "소송", "적자", "갈등", "사고", "위반",
            "불매", "의혹", "과징금", "중단", "부진", "폭락", "철회", "반발", "경고", "조사", "압수수색", "파업"]

UseCaseT = Literal["POLICY", "GEO_RISK", "STAKEHOLDER", "MEDIA"]
Polarity = Literal["POSITIVE", "NEGATIVE", "NEUTRAL"]


class DocAnalysis(BaseModel):
    index: int
    use_case: UseCaseT
    sentiment: Polarity
    sentiment_score: float = Field(ge=-1, le=1)
    impact_score: int = Field(ge=0, le=100)
    impact_direction: Polarity
    keywords: list[str]
    summary: str
    stakeholders: list[str]
    topic: Literal["GENERAL", "REAL_ESTATE"] = "GENERAL"


class BatchAnalysis(BaseModel):
    results: list[DocAnalysis]


def _text_of(row: dict) -> str:
    return " ".join(str(v) for k, v in row.items() if k not in ("link", "url", "href") and v)


def analyze_rule_based(row: dict, index: int, default_use_case: str, watchlist: list[str],
                       stakeholder_names: list[str]) -> DocAnalysis:
    text = _text_of(row)
    hits = {uc: [w for w in words if w in text] for uc, words in LEXICON.items()}
    best = max(hits, key=lambda k: len(hits[k]))
    use_case = best if hits[best] else default_use_case
    pos = [w for w in POSITIVE if w in text]
    neg = [w for w in NEGATIVE if w in text]
    raw = len(pos) - len(neg)
    score = max(-1.0, min(1.0, raw / 3))
    sentiment = "POSITIVE" if raw > 0 else "NEGATIVE" if raw < 0 else "NEUTRAL"
    watch_hits = [w for w in watchlist if w and w in text]
    impact = min(100, 10 + 12 * sum(len(v) for v in hits.values()) + 25 * len(watch_hits) + 10 * len(neg))
    if not (watch_hits or any(hits.values()) or neg):
        impact = 5
    people = [n for n in stakeholder_names if n in text]
    kws = list(dict.fromkeys(watch_hits + hits[best] + neg + pos))[:6]
    return DocAnalysis(
        index=index, use_case=use_case, sentiment=sentiment, sentiment_score=round(score, 2),
        impact_score=impact, impact_direction=sentiment, keywords=kws,
        summary=(row.get("title") or text)[:120], stakeholders=people, topic=detect_topic(text),
    )


async def analyze_rows(rows: list[dict], default_use_case: str, watchlist: list[str],
                       stakeholder_names: list[str], batch_size: int = 20) -> list[DocAnalysis]:
    out: list[DocAnalysis] = []
    for start in range(0, len(rows), batch_size):
        chunk = rows[start:start + batch_size]
        payload = [{"index": i, **{k: str(v)[:600] for k, v in r.items()}} for i, r in enumerate(chunk)]
        user = (
            f"기본 use_case: {default_use_case}\nwatchlist: {', '.join(watchlist) or '(없음)'}\n"
            f"알려진 이해관계자: {', '.join(stakeholder_names[:200]) or '(없음)'}\n\n"
            f"문서 목록(JSON):\n{json.dumps(payload, ensure_ascii=False)}"
        )
        res = await structured(BatchAnalysis, ANALYZE_SYSTEM, user)
        by_idx = {r.index: r for r in res.results} if res else {}
        for i, r in enumerate(chunk):
            a = by_idx.get(i) or analyze_rule_based(r, i, default_use_case, watchlist, stakeholder_names)
            out.append(a.model_copy(update={"index": start + i}))
    return out
