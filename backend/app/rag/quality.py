"""데이터 품질(DQ) 게이트 — 6개 차원(완전성·유효성·유일성·일관성·적시성·신뢰성)을 점수화.

score = Σ(차원 가중치 × 차원 점수), 0~1. min_quality(기본 0.6) 미만이거나 필수 차원(완전성·유효성·유일성)
미달이면 QUARANTINED → RAG 색인 제외.
격리 문서는 사람이 검토해 RELEASED(색인) 또는 유지한다. 판단 근거는 flags로 남겨 개선 루프가 활용한다.
"""
import hashlib
import re
from datetime import UTC, datetime
from urllib.parse import urlparse

WEIGHTS = {"completeness": 0.25, "validity": 0.2, "uniqueness": 0.2, "consistency": 0.1,
           "timeliness": 0.1, "credibility": 0.15}

# 출처 신뢰 등급(도메인 접미사 기준). 공공 > 공식 통계 > 언론 > 기타
TRUST = [(".go.kr", 1.0), ("reb.or.kr", 1.0), (".or.kr", 0.85), (".re.kr", 0.85), ("news", 0.7), (".co.kr", 0.65)]


def simhash(text: str, bits: int = 64) -> str:
    """문자 3-gram SimHash — 근사 중복(재게시·표현만 바뀐 기사) 탐지."""
    v = [0] * bits
    t = re.sub(r"\s+", "", text)
    for i in range(max(len(t) - 2, 1)):
        h = int.from_bytes(hashlib.blake2b(t[i:i + 3].encode(), digest_size=8).digest(), "big")
        for b in range(bits):
            v[b] += 1 if h >> b & 1 else -1
    return f"{sum(1 << b for b in range(bits) if v[b] > 0):016x}"


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def credibility(url: str | None) -> float:
    host = (urlparse(url).hostname or "") if url else ""
    for suffix, score in TRUST:
        if suffix in host:
            return score
    return 0.5


def assess(title: str, url: str | None, text: str, facts: dict, recent_hashes: list[str],
           published: datetime | None = None, min_quality: float = 0.6) -> dict:
    flags: list[str] = []
    dims: dict[str, float] = {}

    # 완전성: 제목·링크·본문 길이
    c = 1.0
    if len(title.strip()) < 8:
        c -= 0.5
        flags.append("제목 너무 짧음")
    if not url:
        c -= 0.3
        flags.append("원문 링크 없음")
    if len(text) < 20:
        c -= 0.2
        flags.append("본문 정보 부족")
    dims["completeness"] = max(c, 0.0)

    # 유효성: 링크 스킴, 제어문자/깨진 문자
    v = 1.0
    if url and urlparse(url).scheme not in ("http", "https"):
        v -= 0.6
        flags.append("유효하지 않은 링크")
    if "�" in text or re.search(r"[\x00-\x08]", text):
        v -= 0.5
        flags.append("깨진 문자")
    dims["validity"] = max(v, 0.0)

    # 유일성: SimHash 해밍거리 ≤ 3 → 근사 중복
    sh = simhash(title + " " + text)
    dup = any(hamming(sh, h) <= 3 for h in recent_hashes)
    dims["uniqueness"] = 0.0 if dup else 1.0
    if dup:
        flags.append("근사 중복 문서")

    # 일관성: 비정상 수치(가격 0원·1조 초과, 금리 30% 초과)
    k = 1.0
    if any(p <= 0 or p > 1_000_000_000_000 for p in facts.get("prices_won", [])):
        k -= 0.5
        flags.append("비정상 가격 수치")
    if any(r > 30 for r in facts.get("interest_pct", [])):  # 일반 비율(설문 94.9% 등)은 제외, 금리 문맥만
        k -= 0.3
        flags.append("비정상 금리 수치")
    if any(r > 100 for r in facts.get("rates_pct", [])):
        k -= 0.2
        flags.append("100% 초과 비율")
    dims["consistency"] = max(k, 0.0)

    # 적시성: 본문 날짜/게시일 기준 180일 경과 시 감점
    t = 1.0
    ref = published
    if ref is None and facts.get("dates"):
        try:
            ref = datetime.fromisoformat(max(facts["dates"])).replace(tzinfo=UTC)
        except ValueError:
            ref = None
    if ref is not None:
        age = (datetime.now(UTC) - ref).days
        if age > 180:
            t = 0.4
            flags.append(f"오래된 정보({age}일)")
    dims["timeliness"] = t

    dims["credibility"] = credibility(url)

    score = round(sum(WEIGHTS[k_] * dims[k_] for k_ in WEIGHTS), 3)
    # 필수 차원: 중복·유효성·완전성 미달은 다른 차원 점수로 보완할 수 없다(가중합 우회 방지)
    hard_fail = dup or dims["validity"] < 0.5 or dims["completeness"] < 0.5
    status = "QUARANTINED" if hard_fail or score < min_quality else "ACCEPTED"
    return {"score": score, "dims": dims, "flags": flags, "status": status, "simhash": sh}
