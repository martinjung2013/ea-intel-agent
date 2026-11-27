"""단위 테스트: 추출기, 내보내기, 분석(규칙 엔진), 알림 규칙, 명세 검증."""
import pytest

from app.agent.analysis import analyze_rule_based
from app.crawler.export import to_csv
from app.crawler.extractor import count_matches, dedup, extract
from app.crawler.spec import CrawlSpec
from app.models import AlertRule, Document
from app.services.alerts import evaluate_rules

HTML = """<ul>
<li class="it"><a class="t" href="/a/1">제목 하나</a><span class="p">1,000원</span></li>
<li class="it"><a class="t" href="/a/2">제목 둘</a><span class="p">2,000원</span></li>
<li class="it"><a class="t" href="https://x.com/a/3">제목 셋</a></li>
</ul>"""


def spec(**kw):
    base = {"url": "https://site.test/list", "fields": [{"name": "title", "selector": "a.t"},
                                                        {"name": "link", "selector": "a.t", "attr": "href"}]}
    base.update(kw)
    return CrawlSpec.model_validate(base)


def test_extract_zip_mode_absolutizes_links():
    rows = extract(HTML, spec())
    assert len(rows) == 3
    assert rows[0] == {"title": "제목 하나", "link": "https://site.test/a/1"}
    assert rows[2]["link"] == "https://x.com/a/3"


def test_extract_item_mode_and_required_filter():
    s = spec(item_selector="li.it", fields=[{"name": "title", "selector": "a.t"},
                                            {"name": "price", "selector": ".p", "required": True}])
    rows = extract(HTML, s)
    assert [r["price"] for r in rows] == ["1,000원", "2,000원"]  # 가격 없는 3번째 항목은 제외


def test_prefix_option():
    s = spec(fields=[{"name": "link", "selector": "a.t", "attr": "href", "prefix": "https://m.site.test"}])
    assert extract(HTML, s)[0]["link"] == "https://m.site.test/a/1"


def test_dedup_and_count():
    rows = [{"link": "a"}, {"link": "a"}, {"link": "b"}]
    assert dedup(rows, "link") == [{"link": "a"}, {"link": "b"}]
    assert count_matches(HTML, "li.it") == 3


def test_spec_rejects_duplicate_fields_and_bad_pages():
    with pytest.raises(ValueError):
        spec(fields=[{"name": "a", "selector": "x"}, {"name": "a", "selector": "y"}])
    with pytest.raises(ValueError):
        spec(pagination={"max_pages": 0})
    assert spec().resolved_dedup_key() == "link"


def test_csv_columns_order_and_timestamp():
    out = to_csv([{"title": "t", "link": "l"}], ["title", "link"], include_timestamp=True)
    header = out.splitlines()[0]
    assert header == "title,link,collected_at"


def test_rule_based_analysis_policy_negative():
    a = analyze_rule_based({"title": "국회, 플랫폼 규제 개정안 발의… 과징금 상향 논란"}, 0, "MEDIA", ["개정안"], [])
    assert a.use_case == "POLICY"
    assert a.sentiment == "NEGATIVE"
    assert a.impact_score >= 40
    assert "개정안" in a.keywords


def test_rule_based_analysis_neutral_low_impact():
    a = analyze_rule_based({"title": "주말 경기 결과 정리"}, 0, "MEDIA", [], [])
    assert (a.use_case, a.sentiment, a.impact_score) == ("MEDIA", "NEUTRAL", 5)


def test_alert_rule_matching():
    doc = Document(title="미중 관세 갈등 심화", use_case="GEO_RISK", impact_score=70, sentiment="NEGATIVE",
                   summary="", fields={}, url_hash="h")
    r1 = AlertRule(name="통상", keywords=["관세"], use_case="GEO_RISK", min_impact=40, negative_only=False)
    r2 = AlertRule(name="정책", keywords=["개정안"], use_case="POLICY", min_impact=0, negative_only=False)
    r3 = AlertRule(name="부정", keywords=[], use_case=None, min_impact=80, negative_only=True)
    hits = evaluate_rules(doc, [r1, r2, r3])
    assert [h[0].name for h in hits] == ["통상"]
    assert "관세" in hits[0][1]


def test_heuristic_detects_repeated_links_and_next_page():
    from app.agent.selectors import heuristic_selectors

    items = "".join(f'<li class="row"><a class="headline" href="/n/{i}">충분히 긴 기사 제목 {i}</a></li>' for i in range(12))
    html = f'<ul class="list">{items}</ul><ul class="pager"><li class="next"><a href="/p/2">Next →</a></li></ul>'
    p = heuristic_selectors(html)
    assert p.fields[0].selector.endswith("a.headline")
    assert p.next_link_selector == "li.next > a"


def test_heuristic_ignores_navigation_menus():
    from app.agent.selectors import heuristic_selectors

    menu = "".join(f'<li><a href="/m/{i}">메뉴 항목 이름 {i}</a></li>' for i in range(30))
    news = "".join(f'<li><a class="t" href="/n/{i}">정부, 주택 공급 확대 방안 발표… 수도권 공공택지 {i}만호</a></li>'
                   for i in range(10))
    html = f'<div id="gnb"><ul>{menu}</ul></div><div class="list_type"><ul>{news}</ul></div>'
    assert heuristic_selectors(html).fields[0].selector == "div.list_type > ul > li > a.t"
