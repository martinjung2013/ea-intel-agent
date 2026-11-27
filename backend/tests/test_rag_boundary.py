"""RFC 챗봇·SUNMON 연동 경계 시험 (DEC-42).

- B1 수집 범위: 허용 도메인이 비어 있으면 수집을 거부한다(fail-closed, DEC-42 결정 2).
- B2 질의 경계: 클라우드 리소스 식별자(ARN·인스턴스 ID·Azure 리소스 경로·IP)가 든 질문은 422로 거부한다.
  SUNMON 응답 값이 RAG 질의·외부 LLM으로 나가지 않게 막는 방어선이다(DEC-35 조건 ②와 같은 규칙).
- B3 응답 분류: 챗봇이 결과를 지시가 아니라 데이터로 다루도록 `data_classification`·`untrusted_fields`를 붙인다.
- B4 수치 출처: 가격 질문인데 공식 실거래 자료가 없으면 기사 수치로 답하지 않고 보류한다(DEC-42 결정 2).
"""
import pytest

from app.crawler.policy import CrawlPolicyError, check_target
from app.infra.bus import get_bus

SPEC = {"render": "static", "use_case": "POLICY", "topic": "REAL_ESTATE", "item_selector": "li.news_item",
        "fields": [{"name": "title", "selector": "a.title"}, {"name": "link", "selector": "a.title", "attr": "href"},
                   {"name": "desc", "selector": "p.desc", "required": False}]}


# ---------- B1 수집 범위 ----------
async def test_b1_crawl_denied_when_allowlist_empty(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "crawler_allowed_domains", "")
    with pytest.raises(CrawlPolicyError, match="허용 도메인"):
        await check_target("https://www.molit.go.kr/news")


async def test_b1_crawl_allowed_only_for_listed_domains(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "crawler_allowed_domains", "molit.go.kr")
    monkeypatch.setattr(get_settings(), "crawler_block_private_ips", False)
    await check_target("https://www.molit.go.kr/news")
    with pytest.raises(CrawlPolicyError, match="허용되지 않은 도메인"):
        await check_target("https://land.example.com/x")


# ---------- B2 질의 경계 ----------
INTERNAL_QUESTIONS = [
    "arn:aws:ec2:ap-northeast-2:123456789012:instance/i-0123456789abcdef0 서버 근처 아파트 시세는?",
    "인스턴스 i-0123456789abcdef0 이 있는 지역 집값 알려줘",
    "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-a 지역 매매가는?",
    "203.0.113.7 서버가 있는 동네 전세 가격은?",
]


@pytest.mark.parametrize("question", INTERNAL_QUESTIONS)
async def test_b2_ask_rejects_internal_identifiers(app_client, question):
    r = await app_client.post("/api/rag/ask", json={"question": question})
    assert r.status_code == 422, r.text
    assert "내부 시스템 식별자" in r.text
    assert question not in r.text  # 거부 응답에 원문을 되돌려 주지 않는다


async def test_b2_ask_accepts_plain_question(app_client):
    r = await app_client.post("/api/rag/ask", json={"question": "SUNMON 연동 전 주담대 스트레스 금리는?"})
    assert r.status_code == 200, r.text


# ---------- B3 응답 분류 ----------
async def test_b3_ask_marks_public_and_untrusted(app_client, indexed_job):
    r = (await app_client.post("/api/rag/ask", json={"question": "강남구 재건축 아파트 매매 거래 소식 알려줘"})).json()
    assert r["data_classification"] == "public"
    assert r["untrusted_fields"] == ["answer", "citations[].title", "citations[].snippet"]


# ---------- B4 수치 출처 ----------
async def test_b4_price_without_official_data_abstains(app_client, indexed_job):
    r = (await app_client.post("/api/rag/ask", json={"question": "경기 수원시 아파트 전세 가격은 얼마인가요?"})).json()
    assert r["official_used"] is False
    assert r["abstained"] is True and r["confidence"] == 0.0
    assert "공식 실거래 자료가 아직 없어" in r["answer"]
    assert "0.12%" not in r["answer"]  # 기사 수치를 답으로 쓰지 않는다
    assert r["citations"]  # 근거 후보는 그대로 보여 준다(사용자가 직접 확인)


@pytest.fixture
async def indexed_job(app_client, site):
    job = (await app_client.post("/api/agent/plan", json={"spec": {**SPEC, "url": f"{site}/re-news"}})).json()
    await app_client.post(f"/api/jobs/{job['id']}/approve")
    await get_bus().drain()
    return job
