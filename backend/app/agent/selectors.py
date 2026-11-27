"""선택자 추론.

영상에서는 사람이 F12(개발자도구)로 요소를 집어 선택자를 복사했다.
본 에이전트는 이를 자동화한다: LLM이 HTML을 읽고 선택자를 제안 → 실제 HTML로 검증 → 실패 시 휴리스틱.
"""
import re
from collections import Counter

from bs4 import BeautifulSoup, Tag
from pydantic import BaseModel

from app.agent.llm import structured
from app.agent.prompts import INFER_SELECTORS_SYSTEM
from app.crawler.extractor import extract
from app.crawler.spec import CrawlSpec, FieldSpec

_HASHY = re.compile(r"^(css|sc|jsx|_)[-_]?[a-z0-9]{4,}$|\d{3,}", re.I)


class SelectorProposal(BaseModel):
    item_selector: str | None
    fields: list[FieldSpec]
    more_button_selector: str | None
    next_link_selector: str | None
    notes: list[str]


def clean_html(html: str, limit: int = 60000) -> str:
    soup = BeautifulSoup(html, "lxml")
    for t in soup(["script", "style", "noscript", "svg", "iframe", "link", "meta"]):
        t.decompose()
    for t in soup.find_all(True):
        t.attrs = {k: v for k, v in t.attrs.items() if k in ("class", "id", "href", "src", "data-id", "role", "aria-label")}
    body = soup.body or soup
    return str(body)[:limit]


def _seg(el: Tag) -> str:
    classes = [c for c in (el.get("class") or []) if not _HASHY.search(c)]
    return el.name + ("." + ".".join(classes[:2]) if classes else "")


_CHROME = re.compile(r"gnb|lnb|snb|nav|menu|header|footer|util|breadcrumb|quick|sitemap|banner|family", re.I)


def _in_chrome(a: Tag) -> bool:
    """사이트 공통 영역(메뉴·머리글·바닥글) 링크인지 판정 — 본문 목록이 아닌 링크를 후보에서 제외."""
    for p in a.parents:
        if not isinstance(p, Tag) or p.name in ("body", "html"):
            break
        if p.name in ("nav", "header", "footer"):
            return True
        ident = " ".join(p.get("class") or []) + " " + (p.get("id") or "")
        if _CHROME.search(ident):
            return True
    return False


def heuristic_selectors(html: str) -> SelectorProposal:
    """본문 영역에서 '텍스트 길이 합'이 가장 큰 반복 링크 패턴을 제목/링크 필드로 제안.

    단순 개수 기준은 메뉴(짧은 링크 다수)를 고르는 오류가 있어 텍스트 양으로 가중한다.
    """
    soup = BeautifulSoup(html, "lxml")
    sigs: Counter[str] = Counter()
    weight: Counter[str] = Counter()
    for a in soup.find_all("a", href=True):
        txt = a.get_text(" ", strip=True)
        if len(txt) < 8 or _in_chrome(a):
            continue
        # 클래스/ID가 있는 조상까지(최대 4단계) 올라가 선택자를 고정 — 'ul > li > a'처럼 메뉴까지 잡는 광범위 선택자 방지
        chain: list[str] = []
        for p in a.parents:
            if not isinstance(p, Tag) or p.name in ("html", "body", "[document]") or len(chain) >= 4:
                break
            seg = _seg(p)
            chain.append(seg)
            if "." in seg or p.get("id"):
                break
        key = " > ".join(list(reversed(chain)) + [_seg(a)])
        sigs[key] += 1
        weight[key] += min(len(txt), 80)
    notes: list[str] = []
    if not sigs:
        return SelectorProposal(item_selector=None, fields=[FieldSpec(name="title", selector="a", attr="text"),
                                                            FieldSpec(name="link", selector="a", attr="href")],
                                more_button_selector=None, next_link_selector=None,
                                notes=["반복 링크 패턴을 찾지 못했습니다. 동적 페이지라면 browser 렌더링이 필요합니다."])
    sel = max(weight, key=lambda k: (sigs[k] >= 3, weight[k]))
    n = sigs[sel]
    notes.append(f"반복 링크 패턴 '{sel}' {n}건을 제목·링크 후보로 선택(휴리스틱)")
    more = None
    for b in soup.find_all(["a", "button"]):
        if re.search(r"더\s*보기|load\s*more|show\s*more", b.get_text(" ", strip=True), re.I):
            more = _seg(b)
            notes.append(f"'더보기' 버튼 후보: {more}")
            break
    nxt = None
    for a in soup.find_all("a", href=True):
        label = a.get_text(" ", strip=True)
        if re.fullmatch(r"(다음|next|›|»|>)(\s*(페이지|page|›|»|→))?", label, re.I) or a.get("rel") == ["next"]:
            parent = a.parent if isinstance(a.parent, Tag) and a.parent.name not in ("body", "html") else None
            nxt = f"{_seg(parent)} > {_seg(a)}" if parent is not None else _seg(a)
            notes.append(f"'다음 페이지' 링크 후보: {nxt}")
            break
    notes.append("휴리스틱 선택자는 의도와 다른 요소(태그·메뉴 등)를 고를 수 있으니 미리보기를 반드시 확인하세요.")
    return SelectorProposal(item_selector=None,
                            fields=[FieldSpec(name="title", selector=sel, attr="text"),
                                    FieldSpec(name="link", selector=sel, attr="href")],
                            more_button_selector=more, next_link_selector=nxt, notes=notes)


async def infer_selectors(html: str, spec_hint: dict, wanted_fields: list[str], request: str) -> SelectorProposal:
    user = (f"수집 요청: {request or '(없음)'}\n필요 필드: {', '.join(wanted_fields) or 'title, link'}\n"
            f"대상 URL: {spec_hint.get('url')}\n\nHTML(정제본):\n{clean_html(html)}")
    prop = await structured(SelectorProposal, INFER_SELECTORS_SYSTEM, user)
    if prop:
        try:
            probe = CrawlSpec(url=spec_hint["url"], fields=prop.fields, item_selector=prop.item_selector)
            if extract(html, probe):
                return prop
            prop.notes.append("LLM 제안 선택자가 정적 HTML에서 0건 → 휴리스틱으로 대체")
        except Exception as e:  # 잘못된 선택자 문법 등
            prop.notes.append(f"LLM 제안 검증 실패: {e}")
    h = heuristic_selectors(html)
    if prop:
        h.notes = prop.notes + h.notes
    return h
