"""부동산 사실(Fact) 추출 — 규칙 기반(결정적, 오프라인).

정확성 향상의 기반: 답변 속 수치(가격·금리·면적)가 근거 문서의 수치와 일치하는지 검증하고,
지역·거래유형으로 검색을 필터링하는 데 쓴다.
"""
import re

REGIONS = ["서울", "경기", "인천", "부산", "대구", "광주", "대전", "울산", "세종", "강원", "충북", "충남",
           "전북", "전남", "경북", "경남", "제주"]
DEAL_TYPES = ["매매", "전세", "월세", "분양", "청약", "경매"]

_RE_PRICE = re.compile(r"(\d+(?:[.,]\d+)?)\s*억(?:\s*(\d{1,4}(?:,\d{3})?)\s*만)?\s*원?|(\d{1,3}(?:,\d{3})+|\d+)\s*만\s*원")
_RE_RATE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_RE_INTEREST = re.compile(r"(?:금리|이율|이자율|가산금리|LTV|DSR|DTI|대출)[^%\n]{0,15}?(\d+(?:\.\d+)?)\s*%")
_RE_AREA = re.compile(r"(\d+(?:\.\d+)?)\s*(㎡|m2|평)")
_RE_DISTRICT = re.compile(r"([가-힣]{1,6}(?:구|군|시))(?=\s|[·,]|$)")
_RE_DATE = re.compile(r"(\d{4})[.\-/년]\s*(\d{1,2})[.\-/월]\s*(\d{1,2})")


def _won(m: re.Match) -> int:
    """'12억 3,000만원' → 1230000000 원 단위 정수."""
    if m.group(1):
        eok = float(m.group(1).replace(",", ""))
        man = int(m.group(2).replace(",", "")) if m.group(2) else 0
        return int(eok * 100_000_000) + man * 10_000
    return int(m.group(3).replace(",", "")) * 10_000


def extract_facts(text: str) -> dict:
    regions = [r for r in REGIONS if r in text]
    districts = sorted({d for d in _RE_DISTRICT.findall(text) if len(d) >= 2 and d not in ("도시", "시군구")})[:5]
    prices = [_won(m) for m in _RE_PRICE.finditer(text)]
    return {
        "regions": regions,
        "districts": districts,
        "deal_types": [t for t in DEAL_TYPES if t in text],
        "prices_won": prices[:10],
        "rates_pct": [float(x) for x in _RE_RATE.findall(text)][:10],
        "interest_pct": [float(x) for x in _RE_INTEREST.findall(text)][:5],  # 금리·대출 규제 비율만
        "areas": [f"{a}{u}" for a, u in _RE_AREA.findall(text)][:10],
        "dates": [f"{y}-{int(mo):02d}-{int(d):02d}" for y, mo, d in _RE_DATE.findall(text)][:5],
    }


def numbers_in(text: str) -> set[str]:
    """답변 근거 검증용 수치 정규화 집합(가격은 원 단위, 비율은 %값)."""
    out = {str(_won(m)) for m in _RE_PRICE.finditer(text)}
    out |= {f"{float(x):g}%" for x in _RE_RATE.findall(text)}
    out |= {f"{a}{u}" for a, u in _RE_AREA.findall(text)}
    return out
