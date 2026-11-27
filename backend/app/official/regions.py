"""전국 시군구 법정동코드(LAWD_CD)와 질문 속 지역 인식.

코드 원천은 국토교통부 「전국 법정동」 CSV에서 생성한 `lawd_codes.py`(공공데이터포털 15063424).
- 조회 단위(leaf): 실거래가 API의 LAWD_CD로 쓰는 시군구 256개. 일반구가 있는 시는 일반구가 조회 단위다
  (예: 수원시 41110이 아니라 장안구 41111·권선구 41113·팔달구 41115·영통구 41117).
- 그룹: 일반구 보유 시 13개(예: '경기 수원시'), 시도 16개(예: '서울') → 하위 조회 단위 코드 목록으로 확장.
- 이름 규칙: '{시도 약칭} {시군구}' (예: '서울 강남구', '경기 수원시 장안구', '전남광주 광산구', '세종 세종시').
"""
import re

from app.official.lawd_codes import SGG, SIDO

SIDO_SHORT = {
    "서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "대전광역시": "대전",
    "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기", "충청북도": "충북", "충청남도": "충남",
    "경상북도": "경북", "경상남도": "경남", "제주특별자치도": "제주", "강원특별자치도": "강원",
    "전북특별자치도": "전북", "전남광주통합특별시": "전남광주",
}
# 질문 속 시도 표현(약칭·정식·통합 전 명칭) → 시도 정식명
SIDO_MENTIONS: dict[str, str] = {}
for _full, _short in SIDO_SHORT.items():
    SIDO_MENTIONS[_full] = _full
    SIDO_MENTIONS[_short] = _full
SIDO_MENTIONS.update({"광주": "전남광주통합특별시", "전남": "전남광주통합특별시", "전라남도": "전남광주통합특별시",
                      "광주광역시": "전남광주통합특별시", "강원도": "강원특별자치도", "전라북도": "전북특별자치도"})

# 일반 단어와 겹쳐 약칭(접미사 없는 이름)만으로는 인정하지 않는 지명 — 정식 명칭(시·군·구 포함) 필요
RISKY_ALIASES = {"고양", "구리", "음성", "예산", "부여", "공주", "고령", "영광", "장성", "신안", "동해", "남해",
                 "진도", "광산", "보은", "성주", "청도", "의성", "영양", "안성", "광명", "오산", "하남", "양구"}

LAWD_CODES: dict[str, str] = {}          # 조회 단위 이름 → 코드
GROUPS: dict[str, list[str]] = {}        # 그룹 이름 → 조회 단위 코드들
CODE_TO_NAME: dict[str, str] = {}
_ENTRY_SIDO: dict[str, str] = {}         # 이름(조회 단위·시 그룹) → 시도 정식명
_SURFACES: list[tuple[str, str, bool]] = []  # (표현, 이름, 단독 어절 필요 여부)
_PARENT: dict[str, str] = {}             # 일반구 조회 단위 이름 → 상위 시 그룹 이름

for code, sido_full, sgg, parent, gu, is_parent, _created in SGG:
    short = SIDO_SHORT[sido_full]
    if is_parent:
        name = f"{short} {sgg}"
        GROUPS[name] = [c for c, sd, _n, p, _g, _ip, _d in SGG if sd == sido_full and p == sgg]
        _ENTRY_SIDO[name] = sido_full
        forms = [sgg]
    else:
        name = f"{short} {parent} {gu}" if parent else f"{short} {sgg}"
        LAWD_CODES[name] = code
        CODE_TO_NAME[code] = name
        _ENTRY_SIDO[name] = sido_full
        forms = [f"{parent} {gu}", sgg, gu] if parent else [sgg]
        if parent:
            _PARENT[name] = f"{short} {parent}"
    for f in forms:
        _SURFACES.append((f, name, False))
    base = sgg if not parent else None
    if base and base[-1] in "시군구" and len(base) >= 3:
        alias = base[:-1]
        if alias not in SIDO_MENTIONS and alias not in RISKY_ALIASES:
            _SURFACES.append((alias, name, True))

for _code2, _full in SIDO.items():
    _short = SIDO_SHORT[_full]
    GROUPS[_short] = [c for c, sd, *_rest in SGG if sd == _full and not _rest[3]]
    _ENTRY_SIDO[_short] = _full


def resolve(name: str) -> list[str]:
    """이름(조회 단위·그룹) → 조회 단위 코드 목록. 모르는 이름이면 빈 목록."""
    if name in LAWD_CODES:
        return [LAWD_CODES[name]]
    return list(GROUPS.get(name, []))


def _matches(text: str, surface: str, word_only: bool) -> bool:
    if word_only:
        return re.search(rf"(?<![가-힣]){re.escape(surface)}(?![가-힣])", text) is not None
    return surface in text


def find_district(text: str) -> str | None:
    """질문에서 가장 구체적인 지역 이름을 찾는다. 여러 시도에 같은 이름이 있으면 시도 언급이 있을 때만 확정."""
    # 시도 언급은 어절 시작에서만 인정('해운대구'의 '대구'를 대구광역시로 오인하지 않도록)
    mentioned = {full for m, full in SIDO_MENTIONS.items() if re.search(rf"(?<![가-힣]){re.escape(m)}", text)}
    hits: dict[str, int] = {}
    for surface, name, word_only in _SURFACES:
        if _matches(text, surface, word_only):
            hits[name] = max(hits.get(name, 0), len(surface))
    # '포항 남구'처럼 상위 시와 일반구가 따로 언급되면 둘의 일치 길이를 합산해 하위 일반구를 우선
    for leaf, grp in _PARENT.items():
        if leaf in hits and grp in hits:
            hits[leaf] += hits[grp]
    if mentioned:
        scoped = {n: s for n, s in hits.items() if _ENTRY_SIDO[n] in mentioned}
        hits = scoped or ({} if hits and all(_ENTRY_SIDO[n] not in mentioned for n in hits) else hits)
    if not hits:
        if len(mentioned) == 1:  # 시도만 언급 → 시도 그룹
            full = next(iter(mentioned))
            return SIDO_SHORT[full]
        return None
    best = max(hits.values())
    top = [n for n, s in hits.items() if s == best]
    # 같은 길이 후보 중 시 그룹과 그 하위 일반구가 함께 잡히면 더 구체적인(하위) 쪽이 이미 더 길게 잡힌다
    if len(top) == 1:
        return top[0]
    return None  # 모호(예: 시도 언급 없는 '남구', '고성군')
