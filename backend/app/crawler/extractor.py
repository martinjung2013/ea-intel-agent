"""HTML → 레코드 추출 (순수 함수, 네트워크 무관 → 단위 테스트 용이).

두 가지 방식 지원
  1) item_selector 지정: 컨테이너마다 상대 선택자로 필드 추출 (권장, 정렬 오류 없음)
  2) 미지정: 영상 방식처럼 필드별 선택자 결과를 인덱스 순서로 묶음(zip)
"""
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from app.crawler.spec import CrawlSpec, FieldSpec


def _value(el: Tag, f: FieldSpec, base_url: str) -> str:
    if f.attr == "text":
        val = el.get_text(" ", strip=True)
    elif f.attr == "html":
        val = el.decode_contents().strip()
    else:
        raw = el.get(f.attr)
        if raw is None and f.attr == "href":
            a = el.find("a")
            raw = a.get("href") if a else None
        val = (raw if isinstance(raw, str) else " ".join(raw or [])).strip()
        if f.attr in ("href", "src") and val:
            val = f.prefix + val if f.prefix else urljoin(base_url, val)
            if urlparse(val).scheme not in ("http", "https"):
                val = ""  # javascript:, data:, mailto: 등은 버린다(XSS 방지)
    return " ".join(val.split()) if f.attr == "text" else val


def extract(html: str, spec: CrawlSpec, base_url: str | None = None) -> list[dict[str, str]]:
    base = base_url or str(spec.url)
    soup = BeautifulSoup(html, "lxml")
    rows: list[dict[str, str]] = []

    if spec.item_selector:
        for item in soup.select(spec.item_selector):
            row: dict[str, str] = {}
            for f in spec.fields:
                el = item if f.selector in ("", ":scope") else item.select_one(f.selector)
                row[f.name] = _value(el, f, base) if el else ""
            rows.append(row)
    else:
        columns = {f.name: [_value(el, f, base) for el in soup.select(f.selector)] for f in spec.fields}
        n = max((len(v) for v in columns.values()), default=0)
        for i in range(n):
            rows.append({k: (v[i] if i < len(v) else "") for k, v in columns.items()})

    required = [f.name for f in spec.fields if f.required]
    return [r for r in rows if all(r.get(k) for k in required)]


def dedup(rows: list[dict[str, str]], key: str) -> list[dict[str, str]]:
    seen: set[str] = set()
    out = []
    for r in rows:
        k = r.get(key) or str(sorted(r.items()))
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def count_matches(html: str, selector: str) -> int:
    """UI의 '선택자 검증'(영상의 Ctrl+F로 개수 확인 단계)에 사용."""
    return len(BeautifulSoup(html, "lxml").select(selector))
