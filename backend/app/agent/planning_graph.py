"""계획(Plan) 그래프 — 영상의 '항상 계획 단계로 먼저 요청' 원칙을 제품화.

  parse_request → fetch_sample ─┬─(실패)→ finalize
                                └→ infer_selectors? → validate_preview → finalize

결과(plan)는 사람이 검토·승인(Human-in-the-loop)한 뒤에만 실행 그래프로 넘어간다.
"""
import re
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from app.agent.analysis import LEXICON
from app.agent.llm import structured
from app.agent.prompts import PARSE_REQUEST_SYSTEM
from app.agent.selectors import infer_selectors
from app.crawler.extractor import count_matches, extract
from app.crawler.fetcher import fetch_static
from app.crawler.spec import CrawlSpec


class PlanState(TypedDict, total=False):
    request: str
    spec: dict[str, Any]
    wanted_fields: list[str]
    html: str
    notes: list[str]
    questions: list[str]
    warnings: list[str]
    preview: list[dict]
    selector_counts: dict[str, int]
    error: str | None
    plan: dict[str, Any]


class ParsedRequest(BaseModel):
    url: str | None
    use_case: str | None
    wanted_fields: list[str]
    max_pages: int | None
    headless: bool | None
    pagination_mode: str | None
    include_timestamp: bool | None
    notes: list[str]
    questions: list[str]


URL_RE = re.compile(r"https?://[^\s'\"<>）)]+")


def _rule_parse(req: str) -> ParsedRequest:
    url = (URL_RE.search(req) or [None])[0] if req else None
    body = URL_RE.sub(" ", req or "")  # URL 내부 숫자(page=1 등) 오인 방지
    pages = re.search(r"(\d+)\s*(페이지|page)", body)
    hl = None
    if re.search(r"헤드리스[^\n.]*(끄|아니|no|false|보이)", req or "", re.I):
        hl = False
    elif re.search(r"헤드리스", req or ""):
        hl = True
    uc_hits = {uc: sum(w in (req or "") for w in ws) for uc, ws in LEXICON.items()}
    uc = max(uc_hits, key=uc_hits.get) if any(uc_hits.values()) else None
    fields: list[str] = []
    for key, name in (("제목", "title"), ("링크", "link"), ("가격", "price"), ("할인", "discount"),
                      ("상품명", "product"), ("날짜", "date"), ("요약", "summary"), ("언론사", "press")):
        if key in (req or ""):
            fields.append(name)
    return ParsedRequest(url=url, use_case=uc, wanted_fields=fields, max_pages=int(pages.group(1)) if pages else None,
                         headless=hl, pagination_mode="more_button" if "더보기" in (req or "") else None,
                         include_timestamp=True if "타임스탬프" in (req or "") else None,
                         notes=["규칙 기반으로 요청서를 해석했습니다(LLM 미사용)"], questions=[])


def _drop_none(d: Any) -> Any:
    if isinstance(d, dict):
        return {k: _drop_none(v) for k, v in d.items() if v is not None and v != ""}
    if isinstance(d, list):
        return [_drop_none(x) for x in d]
    return d


async def parse_request(state: PlanState) -> PlanState:
    req = state.get("request") or ""
    spec = _drop_none(dict(state.get("spec") or {}))
    if spec.get("fields"):
        spec["fields"] = [f for f in spec["fields"] if f.get("name")]
        if not spec["fields"]:
            spec.pop("fields")
    parsed = None
    if req.strip():
        parsed = await structured(ParsedRequest, PARSE_REQUEST_SYSTEM, req) or _rule_parse(req)
    notes, questions = list(state.get("notes") or []), list(state.get("questions") or [])
    if parsed:
        # 사용자가 폼에 직접 입력한 값이 자연어 해석값보다 우선
        spec.setdefault("url", parsed.url)
        if parsed.use_case in LEXICON or parsed.use_case == "MEDIA":
            spec.setdefault("use_case", parsed.use_case)
        pg = dict(spec.get("pagination") or {})
        if parsed.max_pages:
            pg.setdefault("max_pages", parsed.max_pages)
        if parsed.pagination_mode:
            pg.setdefault("mode", parsed.pagination_mode)
        spec["pagination"] = pg
        if parsed.headless is not None:
            spec.setdefault("headless", parsed.headless)
        if parsed.include_timestamp is not None:
            spec.setdefault("include_timestamp", parsed.include_timestamp)
        notes += parsed.notes
        questions += parsed.questions
    if spec.get("include_timestamp") is None and "include_timestamp" not in spec:
        questions.append("수집 시각(타임스탬프) 컬럼을 CSV에 포함할까요? (기본: 포함)")
    if not spec.get("url"):
        return {"spec": spec, "error": "대상 URL을 찾을 수 없습니다. URL을 입력해 주세요.", "notes": notes,
                "questions": questions}
    return {"spec": spec, "wanted_fields": parsed.wanted_fields if parsed else [], "notes": notes,
            "questions": questions, "error": None}


async def fetch_sample(state: PlanState) -> PlanState:
    try:
        return {"html": await fetch_static(state["spec"]["url"])}
    except Exception as e:
        return {"error": f"샘플 페이지 수집 실패: {e}"}


def _needs_inference(state: PlanState) -> str:
    if state.get("error"):
        return "finalize"
    fields = (state.get("spec") or {}).get("fields") or []
    return "validate_preview" if fields and all(f.get("selector") for f in fields) else "infer_selectors"


async def infer(state: PlanState) -> PlanState:
    spec = dict(state["spec"])
    wanted = list(dict.fromkeys((state.get("wanted_fields") or []) + [f["name"] for f in spec.get("fields") or []]))
    prop = await infer_selectors(state["html"], spec, wanted, state.get("request") or "")
    spec["fields"] = [f.model_dump() for f in prop.fields]
    spec["item_selector"] = spec.get("item_selector") or prop.item_selector
    pg = dict(spec.get("pagination") or {})
    if prop.more_button_selector and not pg.get("more_button_selector"):
        pg["more_button_selector"] = prop.more_button_selector
        pg.setdefault("mode", "more_button")
    if prop.next_link_selector and not pg.get("next_link_selector"):
        pg["next_link_selector"] = prop.next_link_selector
        pg.setdefault("mode", "next_link")
    spec["pagination"] = pg
    return {"spec": spec, "notes": (state.get("notes") or []) + prop.notes}


async def validate_preview(state: PlanState) -> PlanState:
    warnings = list(state.get("warnings") or [])
    try:
        spec = CrawlSpec.model_validate(state["spec"])
    except Exception as e:
        return {"error": f"명세 검증 실패: {e}"}
    html = state["html"]
    counts = {}
    for f in spec.fields:
        sel = f"{spec.item_selector} {f.selector}" if spec.item_selector else f.selector
        try:
            counts[f.name] = count_matches(html, sel)
        except Exception:
            counts[f.name] = -1
            warnings.append(f"'{f.name}' 선택자 문법 오류: {sel}")
    rows = extract(html, spec)
    if not rows:
        warnings.append("정적 HTML에서 0건 추출 — 자바스크립트 렌더링 페이지일 수 있어 browser 모드로 실행합니다.")
    lens = {v for v in counts.values() if v >= 0}
    if not spec.item_selector and len(lens) > 1:
        warnings.append(f"필드별 매칭 수가 다릅니다 {counts} — 행 정렬이 어긋날 수 있으니 item_selector 지정을 권장합니다.")
    if spec.pagination.max_pages > 1 and spec.pagination.mode == "none":
        warnings.append(f"{spec.pagination.max_pages}페이지 요청이지만 페이지 이동 방식(더보기/다음 링크/URL 파라미터)이 "
                        "지정되지 않아 첫 페이지만 수집됩니다.")
    return {"spec": spec.model_dump(mode="json"), "preview": rows[:10], "selector_counts": counts, "warnings": warnings}


async def finalize(state: PlanState) -> PlanState:
    spec = state.get("spec") or {}
    pg = spec.get("pagination") or {}
    per_page = len(state.get("preview") or []) and max((state.get("selector_counts") or {}).values() or [0])
    steps = [
        f"1. 대상 페이지 접속: {spec.get('url')} "
        f"(렌더링: {spec.get('render', 'browser')}, 헤드리스: {spec.get('headless', True)})",
        "2. 필드 추출: " + ", ".join(f"{f['name']}←`{f['selector']}`[{f.get('attr', 'text')}]" for f in spec.get("fields") or []),
        f"3. 페이지네이션: {pg.get('mode', 'none')} / 최대 {pg.get('max_pages', 1)}페이지"
        + (f" / 더보기 `{pg.get('more_button_selector')}`" if pg.get("more_button_selector") else ""),
        "4. 중복 제거 → AI 분석(Use Case 분류·감성·영향도·이해관계자) → 저장(PostgreSQL)",
        "5. 알림 규칙 평가 → 실시간 알림(Kafka→Slack/Telegram/Hermes) → CSV 내보내기",
    ]
    plan = {
        "steps": steps,
        "notes": state.get("notes") or [],
        "questions": state.get("questions") or [],
        "warnings": state.get("warnings") or [],
        "preview": state.get("preview") or [],
        "selector_counts": state.get("selector_counts") or {},
        "estimated_items": (per_page or 0) * (int(pg.get("max_pages", 1) or 1) if pg.get("mode", "none") != "none" else 1),
        "error": state.get("error"),
    }
    return {"plan": plan}


def build_planning_graph():
    g = StateGraph(PlanState)
    g.add_node("parse_request", parse_request)
    g.add_node("fetch_sample", fetch_sample)
    g.add_node("infer_selectors", infer)
    g.add_node("validate_preview", validate_preview)
    g.add_node("finalize", finalize)
    g.add_edge(START, "parse_request")
    g.add_conditional_edges("parse_request", lambda s: "finalize" if s.get("error") else "fetch_sample")
    g.add_conditional_edges("fetch_sample", _needs_inference)
    g.add_edge("infer_selectors", "validate_preview")
    g.add_edge("validate_preview", "finalize")
    g.add_edge("finalize", END)
    return g.compile()


planning_graph = build_planning_graph()
