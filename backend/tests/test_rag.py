"""실시간 하이브리드 RAG 테스트: 사실 추출, 품질 게이트, 하이브리드 검색, 근거 검증 답변,
피드백→평가셋, 데이터 생성, 재귀 개선 루프, 설정 승격."""
import pytest

from app.infra.bus import TOPIC_RAG_INDEXED, get_bus
from app.rag.answer_graph import verify_grounding
from app.rag.facts import extract_facts, numbers_in
from app.rag.quality import assess, simhash
from app.rag.retriever import Hit, expand, tokens

SPEC = {"render": "static", "use_case": "POLICY", "topic": "REAL_ESTATE", "item_selector": "li.news_item",
        "fields": [{"name": "title", "selector": "a.title"}, {"name": "link", "selector": "a.title", "attr": "href"},
                   {"name": "desc", "selector": "p.desc", "required": False}]}


# ---------- 단위 ----------
def test_extract_real_estate_facts():
    f = extract_facts("서울 강남구 대치동 아파트 전용 84㎡가 25억원에 매매. 직전보다 1억 2,000만원 상승, 금리 1.5%")
    assert f["regions"] == ["서울"] and "강남구" in f["districts"]
    assert 2_500_000_000 in f["prices_won"] and 120_000_000 in f["prices_won"]
    assert f["rates_pct"] == [1.5] and f["areas"] == ["84㎡"] and f["deal_types"] == ["매매"]
    assert numbers_in("가격은 25억원") == {"2500000000"}


def test_quality_gate_dimensions():
    ok = assess("정부, 주택담보대출 DSR 규제 강화 발표", "https://www.molit.go.kr/a", "금리 1.5% 적용", {}, [])
    assert ok["status"] == "ACCEPTED" and ok["dims"]["credibility"] == 1.0
    short = assess("짧음", None, "x", {}, [])
    assert short["status"] == "QUARANTINED" and "제목 너무 짧음" in short["flags"]
    dup = assess("정부, 주택담보대출 DSR 규제 강화 발표", "https://a.co.kr/b", "금리 1.5% 적용", {},
                 [simhash("정부, 주택담보대출 DSR 규제 강화 발표 금리 1.5% 적용")])
    assert dup["status"] == "QUARANTINED" and "근사 중복 문서" in dup["flags"]
    bad = assess("서울 아파트 가격 이상치 테스트 기사", "https://a.co.kr", "금리 95%", extract_facts("주담대 금리 95%"), [])
    assert "비정상 금리 수치" in bad["flags"]
    survey = assess("사관생도 설문조사 결과 공개 보도자료", "https://a.co.kr", "응답 94.9%", extract_facts("응답률 94.9%"), [])
    assert not any("금리" in f for f in survey["flags"])  # 일반 비율은 금리 오탐 아님


def test_query_expansion_and_tokens():
    assert "주택담보대출" in expand("주담대 규제")
    assert "아파" in tokens("아파트값은")


def test_grounding_rejects_unsupported_numbers():
    h = Hit("c1", "d1", "서울 강남구 아파트가 25억원에 거래됐다.", 1.0)
    ok, unsup, sup = verify_grounding("강남구 아파트가 25억원에 거래됐다 [1].", [h], [1])
    assert ok and not unsup and sup == 1.0
    ok2, unsup2, _ = verify_grounding("강남구 아파트가 30억원에 거래됐다 [1].", [h], [1])
    assert not ok2 and unsup2


# ---------- 통합 ----------
@pytest.fixture
async def indexed_job(app_client, site):
    job = (await app_client.post("/api/agent/plan", json={"spec": {**SPEC, "url": f"{site}/re-news"}})).json()
    await app_client.post(f"/api/jobs/{job['id']}/approve")
    await get_bus().drain()
    return job


async def test_realtime_indexing_with_quality_gate(app_client, indexed_job):
    j = (await app_client.get(f"/api/jobs/{indexed_job['id']}")).json()
    assert j["status"] == "SUCCEEDED", j["error"]
    evt = [p for t, p in get_bus().published if t == TOPIC_RAG_INDEXED and p["job_id"] == indexed_job["id"]]
    assert evt and evt[0]["indexed"] >= 7 and evt[0]["quarantined"] >= 1  # '짧음' 기사는 격리
    q = (await app_client.get("/api/quality/documents", params={"status": "QUARANTINED"})).json()
    assert any(d["title"] == "짧음" for d in q)
    summ = (await app_client.get("/api/quality/summary")).json()
    assert summ["chunks"] > 0 and 0 < summ["pass_rate"] <= 1 and summ["vector_backend"] == "memory"


async def test_hybrid_rag_answer_grounded_with_citations(app_client, indexed_job):
    # 가격 의도어가 없는 질문 → 기사 근거 경로(가격 질문은 공식 실거래 경로: test_official 참조)
    r = (await app_client.post("/api/rag/ask", json={"question": "강남구 재건축 아파트 매매 거래 소식 알려줘"})).json()
    assert r["official_used"] is False
    assert r["citations"] and "강남구" in r["citations"][0]["title"]
    assert r["grounded"] is True and "25억" in r["answer"]
    r2 = (await app_client.post("/api/rag/ask", json={"question": "주담대 스트레스 금리는?"})).json()  # 동의어 확장
    assert any("주택담보대출" in c["title"] for c in r2["citations"][:2])
    fb = await app_client.post(f"/api/rag/queries/{r2['query_id']}/feedback",
                               json={"rating": -1, "correction": "스트레스 DSR 가산금리 1.5%"})
    assert fb.json()["eval_item_created"] is True
    items = (await app_client.get("/api/eval/items", params={"origin": "feedback"})).json()
    assert any(i["expected_answer"] == "스트레스 DSR 가산금리 1.5%" for i in items)


async def test_data_generation_eval_and_recursive_improvement(app_client, indexed_job):
    gen = (await app_client.post("/api/eval/generate", params={"n": 20})).json()
    assert gen["created"] > 0 and gen["method"] == "template"
    ev = (await app_client.post("/api/eval/run")).json()
    m = ev["metrics"]
    assert m["n"] > 0 and all(0 <= m[k] <= 1 for k in ("hit_at_k", "mrr", "answer_acc", "grounded_rate", "accuracy"))

    run = await app_client.post("/api/improve/run")
    assert run.status_code == 202
    await get_bus().drain()
    out = (await app_client.get(f"/api/improve/runs/{run.json()['run_id']}")).json()
    assert out["status"] == "DONE", out["error"]
    assert out["iterations"] and out["recommendations"]
    assert out["best"]["accuracy"] >= out["baseline"]["accuracy"]  # 단조 비감소(가드레일)
    if out["best_config_id"]:
        cfgs = (await app_client.get("/api/rag/configs")).json()
        cand = next(c for c in cfgs if c["id"] == out["best_config_id"])
        assert cand["status"] == "CANDIDATE"
        pr = await app_client.post(f"/api/rag/configs/{cand['id']}/promote")
        assert pr.json()["status"] == "ACTIVE"
        actives = [c for c in (await app_client.get("/api/rag/configs")).json() if c["status"] == "ACTIVE"]
        assert len(actives) == 1


async def test_quarantine_release_and_permissions(app_client, indexed_job):
    q = (await app_client.get("/api/quality/documents", params={"status": "QUARANTINED"})).json()
    target = next(d for d in q if d["title"] == "짧음")
    r = await app_client.post(f"/api/quality/documents/{target['id']}/release")
    assert r.status_code == 200 and r.json()["indexed"] == 1


async def test_relevance_gate_abstains_on_unrelated_question(app_client, indexed_job):
    r = (await app_client.post("/api/rag/ask", json={"question": "반도체 수출 통제 협상 결과는?"})).json()
    assert r["abstained"] is True and r["confidence"] == 0.0 and r["relevance"] < 0.5


async def test_eval_has_hard_and_unanswerable_items_and_is_deterministic(app_client, indexed_job):
    from app.rag.config_service import get_active
    from app.rag.evaluation import evaluate

    await app_client.post("/api/eval/generate", params={"n": 20})
    kinds = {i["kind"] for i in (await app_client.get("/api/eval/items")).json()}
    assert {"lookup", "body", "unanswerable"} <= kinds
    params = {**(await get_active()).params, "_now": "2026-11-27T00:00:00+00:00"}
    m1, m2 = await evaluate(params), await evaluate(params)
    assert m1 == m2 and m1["n_unanswerable"] >= 6 and m1["abstain_acc"] >= 0.8


async def test_delete_source_with_job_history(app_client, site):
    spec = {**SPEC, "url": f"{site}/re-news"}
    src = (await app_client.post("/api/sources", json={"name": "삭제 테스트", "use_case": "POLICY", "spec": spec})).json()
    await app_client.post(f"/api/sources/{src['id']}/run")
    await get_bus().drain()
    assert (await app_client.delete(f"/api/sources/{src['id']}")).status_code == 204
    assert all(s["id"] != src["id"] for s in (await app_client.get("/api/sources")).json())


def test_recursive_loop_caps(monkeypatch):
    """CLAUDE.md 규칙: 1회 실행 시 데이터 재귀 루프 ≤ 6회, flow 재귀 루프 ≤ 3회."""
    from app.config import get_settings
    from app.rag.answer_graph import FLOW_LOOP_MAX, route
    from app.rag.improve_graph import DATA_LOOP_MAX, decide, max_iterations

    assert (DATA_LOOP_MAX, FLOW_LOOP_MAX) == (6, 3)
    monkeypatch.setattr(get_settings(), "improve_max_iterations", 50)  # 설정으로 상한 초과 시도
    assert max_iterations() == 6
    big_gain = {"history": [{"gain": 1.0}]}
    assert decide({**big_gain, "iteration": 5}) == "propose"
    assert decide({**big_gain, "iteration": 6}) == "diagnose"  # 개선 중이어도 6회에서 종료
    h = [Hit("c", "d", "x", 1.0)]
    assert route({"attempt": 2, "hits": h, "grounded": False, "answer": ""}) == "broaden"
    assert route({"attempt": 3, "hits": h, "grounded": False, "answer": ""}) == "finalize"  # 3회에서 종료


async def test_flow_loop_runs_at_most_three_attempts(app_client, indexed_job):
    from app.rag.answer_graph import answer
    from app.rag.config_service import get_active

    r = await answer("가상의 무지개시티 99단지 분담금은?", (await get_active()).params, use_llm=False)
    assert 1 <= r["attempts"] <= 3
