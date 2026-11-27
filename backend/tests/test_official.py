"""공식 수치(국토교통부 실거래가) 테스트: 명세 파싱·보안, 지역 인식, 멱등 동기화,
가격 질문의 공식 근거 우선 답변, 기사 수치 교차검증, 공식 경로 사용 전후 수치 정확도 비교."""
import pytest
from conftest import MOLIT_KEY

from app.config import get_settings
from app.infra.bus import get_bus
from app.official.molit import OfficialApiError, parse_trades
from app.official.regions import find_district
from app.official.service import format_won
from app.rag.facts import numbers_in

XML = ('<response><header><resultCode>000</resultCode><resultMsg>OK</resultMsg></header><body><items>'
       '<item><sggCd>11680</sggCd><umdNm>대치동</umdNm><aptNm>은마</aptNm><excluUseAr>84.43</excluUseAr>'
       '<dealYear>2026</dealYear><dealMonth>10</dealMonth><dealDay>3</dealDay><dealAmount>245,000</dealAmount>'
       '<floor>8</floor><buildYear>1979</buildYear><cdealType>O</cdealType></item>'
       '<item><sggCd>11680</sggCd><umdNm>대치동</umdNm><aptNm>은마</aptNm><excluUseAr>84.43</excluUseAr>'
       '<dealYear>2026</dealYear><dealMonth>10</dealMonth><dealDay></dealDay><dealAmount>1</dealAmount></item>'
       '</items><totalCount>2</totalCount></body></response>')


def test_parse_spec_fields_cancel_and_bad_rows():
    rows, total = parse_trades(XML)
    assert total == 2 and len(rows) == 1  # 계약일 결측 행 제외
    r = rows[0]
    assert r["price_won"] == 2_450_000_000 and r["area_m2"] == 84.43 and r["cancelled"] is True
    assert r["deal_date"].isoformat() == "2026-10-03"


def test_parse_rejects_dtd_and_reports_auth_error():
    with pytest.raises(OfficialApiError):
        parse_trades('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><response/>')
    with pytest.raises(OfficialApiError, match="SERVICE_KEY"):
        parse_trades("<OpenAPI_ServiceResponse><cmmMsgHeader><returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR"
                     "</returnAuthMsg></cmmMsgHeader></OpenAPI_ServiceResponse>")


def test_district_recognition_and_won_format():
    assert find_district("강남 아파트 매매가 얼마?") == "서울 강남구"
    assert find_district("서초구 반포동 시세") == "서울 서초구"
    assert find_district("중구 아파트 가격") is None  # 다른 광역시에도 있는 이름 → 서울 언급 필요
    assert find_district("서울 중구 아파트 가격") == "서울 중구"
    for won in (2_450_000_000, 2_500_000_000, 380_000_000):
        assert numbers_in(format_won(won)) == {str(won)}


@pytest.fixture
async def official_ready(app_client, site, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "molit_api_url", f"{site}/molit-api")
    monkeypatch.setattr(s, "data_go_kr_service_key", MOLIT_KEY)
    r = await app_client.post("/api/official/sync", json={"districts": ["서울 강남구", "서울 서초구"],
                                                          "months": ["202610", "202611"]})
    assert r.status_code == 202
    await get_bus().drain()
    return app_client


async def test_sync_is_idempotent_and_requires_key(official_ready, monkeypatch):
    c = official_ready
    summ = (await c.get("/api/official/summary")).json()
    counts = {d["district"]: d["trades"] for d in summ["districts"]}
    assert counts["서울 강남구"] == 6 and counts["서울 서초구"] == 3 and summ["key_configured"]
    await c.post("/api/official/sync", json={"districts": ["서울 강남구"], "months": ["202610"]})
    await get_bus().drain()
    again = {d["district"]: d["trades"] for d in (await c.get("/api/official/summary")).json()["districts"]}
    assert again["서울 강남구"] == 6  # 중복 저장 없음
    monkeypatch.setattr(get_settings(), "data_go_kr_service_key", "")
    assert (await c.post("/api/official/sync", json={})).status_code == 409
    assert (await c.post("/api/official/sync", json={"districts": ["부산 해운대구"]})).status_code in (409, 422)


async def test_price_question_uses_official_stats_first(official_ready):
    c = official_ready
    st = (await c.get("/api/official/stats", params={"question": "강남구 대치동 은마 2026년 10월 매매가는?"})).json()
    assert st["parsed"]["umd"] == "대치동" and st["parsed"]["apt"] == "은마" and st["parsed"]["month"] == "202610"
    assert st["stats"]["count"] == 3 and st["stats"]["max"] == 2_500_000_000  # 해제 거래(30억) 제외
    assert st["stats"]["median"] == 2_450_000_000

    r = (await c.post("/api/rag/ask", json={"question": "강남구 대치동 은마 2026년 10월 매매가는 얼마인가요?"})).json()
    assert r["official_used"] is True and r["grounded"] is True
    assert r["citations"][0]["document_id"].startswith("official:") and "국토교통부" in r["citations"][0]["title"]
    assert "24억 5,000만원" in r["answer"] and "[1]" in r["answer"]
    assert "30억" not in r["answer"]


async def test_no_official_data_is_disclosed(official_ready):
    r = (await official_ready.post("/api/rag/ask", json={"question": "송파구 아파트 매매 가격은?"})).json()
    assert r["official_used"] is False
    assert "공식 실거래 자료가 아직 없어" in r["answer"] or r["abstained"]


def test_article_figure_cross_check():
    from app.rag.answer_graph import official_answer
    from app.rag.retriever import Hit

    off = {"sentence": "국토교통부 실거래가 기준 서울 강남구 아파트 매매는 중위 24억 5,000만원입니다.",
           "stats": {"min": 2_380_000_000, "max": 2_520_000_000}, "short": "강남"}
    hits = [Hit("official", "official:x", "공식", 1.0),
            Hit("c1", "d1", "강남구 아파트가 40억원에 거래됐다는 보도가 나왔다.", 0.5)]
    ans, used = official_answer("강남구 아파트 매매가는?", off, hits)
    assert "40억원" in ans and "벗어나 공식 수치를 우선" in ans and used[0] == 1 and 2 in used


async def test_numeric_accuracy_improves_with_official_source(official_ready):
    """같은 수치 문항을 공식 경로 사용/미사용으로 평가 — '기사 문장 대신 공식 수치' 효과 측정."""
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import EvalItem
    from app.rag.config_service import get_active
    from app.rag.evaluation import evaluate

    await official_ready.post("/api/eval/generate", params={"n": 5})
    async with SessionLocal() as db:
        items = list((await db.scalars(select(EvalItem).where(EvalItem.origin == "official"))).all())
    assert len(items) >= 2  # 강남 2026-10(3건), 서초 2026-10(3건)
    params = {**(await get_active()).params, "_now": "2026-11-27T00:00:00+00:00"}
    with_official = await evaluate({**params, "use_official": True}, items)
    without = await evaluate({**params, "use_official": False}, items)
    assert with_official["answer_acc"] == 1.0
    assert with_official["answer_acc"] > without["answer_acc"]


def test_nationwide_lawd_table_matches_official_file():
    """국토교통부 전국 법정동(20260729) 기준: 시도 16, 시군구 269 = 조회 단위 256 + 일반구 보유 시 13."""
    from app.official.lawd_codes import SGG, SIDO
    from app.official.regions import CODE_TO_NAME, GROUPS, LAWD_CODES, resolve

    assert len(SIDO) == 16 and len(SGG) == 269
    assert len(LAWD_CODES) == 256 and len(CODE_TO_NAME) == 256
    assert all(len(c) == 5 and c.isdigit() for c in LAWD_CODES.values())
    assert sum(1 for g in GROUPS if " " in g) == 13  # 일반구 보유 시
    # 최근 행정구역 개편 반영(기억이 아니라 원천 파일 기준)
    assert LAWD_CODES["인천 제물포구"] == "28125" and LAWD_CODES["인천 검단구"] == "28290"
    assert LAWD_CODES["전남광주 광산구"] == "12330" and LAWD_CODES["대구 군위군"] == "27720"
    assert not any(c[:2] in ("42", "45", "29", "46") for c in LAWD_CODES.values())  # 구 강원·전북·광주·전남 코드 없음
    assert resolve("경기 수원시") == ["41111", "41113", "41115", "41117"]  # 시는 일반구로 조회
    assert "41110" not in LAWD_CODES.values()
    assert len(resolve("서울")) == 25 and resolve("세종") == ["36110"]


def test_nationwide_district_disambiguation():
    cases = {
        "수원 장안구 아파트 시세": "경기 수원시 장안구",
        "수원 아파트 가격": "경기 수원시",
        "포항 남구 아파트 매매가": "경북 포항시 남구",
        "인천 제물포구 시세": "인천 제물포구",
        "광주 광산구 아파트 가격": "전남광주 광산구",
        "경기 광주시 아파트 가격": "경기 광주시",
        "강원 고성군 아파트 가격": "강원 고성군",
        "해운대구 아파트 시세": "부산 해운대구",
        "서울 아파트 가격": "서울",
        "세종 아파트 가격": "세종",
        "남구 아파트 가격": None,       # 5개 시도에 존재 → 시도 언급 필요
        "고성군 아파트 가격": None,      # 강원·경남
        "고양이 사료 가격": None,        # '고양' 약칭 오인 방지
        "예산이 부족한 아파트 가격": None,  # '예산' 약칭 오인 방지
    }
    for text, expected in cases.items():
        assert find_district(text) == expected, (text, find_district(text))
