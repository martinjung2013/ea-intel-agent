"""통합 테스트: LangGraph 계획 그래프, 정책(robots), API 전체 흐름(계획→승인→실행→분석→알림→CSV)."""
import csv
import io

import pytest

from app.agent.planning_graph import planning_graph
from app.crawler.policy import CrawlPolicyError, check_allowed
from app.infra.bus import TOPIC_ALERT_CREATED, TOPIC_CRAWL_COMPLETED, get_bus


def _chromium_available() -> bool:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            b = p.chromium.launch()
            b.close()
        return True
    except Exception:
        return False


async def test_robots_blocks_disallowed_path(site):
    await check_allowed(f"{site}/news")
    with pytest.raises(CrawlPolicyError):
        await check_allowed(f"{site}/private/x")


async def test_planning_graph_infers_selectors_from_natural_language(site):
    req = f"{site}/news?page=1 페이지에서 기사 제목과 원문 링크만 CSV로 정리해줘. 3페이지까지, 헤드리스로."
    out = await planning_graph.ainvoke({"request": req, "spec": {}})
    plan = out["plan"]
    assert plan["error"] is None
    assert out["spec"]["pagination"]["max_pages"] == 3
    assert out["spec"]["headless"] is True
    assert {f["name"] for f in out["spec"]["fields"]} == {"title", "link"}
    assert plan["selector_counts"]["title"] == 40
    assert plan["preview"][0]["link"].startswith(site + "/article/")


async def test_planning_graph_reports_missing_url():
    out = await planning_graph.ainvoke({"request": "기사 제목만 모아줘", "spec": {}})
    assert "URL" in out["plan"]["error"]


async def test_api_end_to_end_static_url_param(app_client, site):
    spec = {"url": f"{site}/news", "render": "static", "use_case": "MEDIA",
            "fields": [{"name": "title", "selector": "a.title"}, {"name": "link", "selector": "a.title", "attr": "href"}],
            "pagination": {"mode": "url_param", "url_param": "page", "max_pages": 2}}
    r = await app_client.post("/api/agent/plan", json={"spec": spec})
    assert r.status_code == 200, r.text
    job = r.json()
    assert job["status"] == "AWAITING_APPROVAL"
    assert job["plan"]["selector_counts"] == {"title": 40, "link": 40}

    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import AuditLog

    async with SessionLocal() as db:
        targets = (await db.scalars(select(AuditLog.target).where(AuditLog.action == "job.plan"))).all()
    assert job["id"] in targets  # 감사 로그에 계획 대상 ID 기록

    r = await app_client.post(f"/api/jobs/{job['id']}/approve")
    assert r.json()["status"] == "QUEUED"
    await get_bus().drain()

    j = (await app_client.get(f"/api/jobs/{job['id']}")).json()
    assert j["status"] == "SUCCEEDED", j["error"]
    assert j["item_count"] == 80 and j["new_count"] == 80
    assert j["alert_count"] > 0
    topics = [t for t, _ in get_bus().published]
    assert TOPIC_CRAWL_COMPLETED in topics and TOPIC_ALERT_CREATED in topics

    docs = (await app_client.get("/api/documents", params={"job_id": job["id"], "limit": 500})).json()
    assert docs["total"] == 80
    ucs = {d["use_case"] for d in docs["items"]}
    assert {"POLICY", "GEO_RISK"} <= ucs

    exp = await app_client.get(f"/api/jobs/{job['id']}/export")
    rows = list(csv.reader(io.StringIO(exp.content.decode("utf-8-sig"))))
    assert rows[0] == ["title", "link", "collected_at"] and len(rows) == 81

    # 재실행 시 중복 문서는 신규로 저장되지 않음
    await app_client.post(f"/api/jobs/{job['id']}/approve")
    await get_bus().drain()
    j2 = (await app_client.get(f"/api/jobs/{job['id']}")).json()
    assert j2["status"] == "SUCCEEDED" and j2["new_count"] == 0

    dash = (await app_client.get("/api/dashboard/summary")).json()
    assert dash["kpi"]["total_documents"] >= 80
    assert set(dash["use_cases"]) == {"POLICY", "GEO_RISK", "STAKEHOLDER", "MEDIA"}
    assert (await app_client.get("/api/alerts", params={"status": "OPEN"})).json()["total"] > 0


async def test_api_validation_errors(app_client):
    assert (await app_client.post("/api/agent/plan", json={})).status_code == 422
    assert (await app_client.post("/api/jobs/nope/approve")).status_code == 409
    r = await app_client.post("/api/sources", json={"name": "x", "use_case": "MEDIA", "schedule_cron": "bad cron",
                                                     "spec": {"url": "https://a.test",
                                                              "fields": [{"name": "t", "selector": "a"}]}})
    assert r.status_code == 422


@pytest.mark.skipif(not _chromium_available(), reason="Playwright Chromium 미설치")
async def test_browser_more_button_three_pages_yields_120(app_client, site):
    """영상 시나리오 재현: '더보기' 3페이지 수집 → 120건, 1열 제목·2열 링크 + 타임스탬프 CSV."""
    spec = {"url": f"{site}/news-more", "render": "browser", "headless": True, "use_case": "MEDIA",
            "fields": [{"name": "title", "selector": "a.title"}, {"name": "link", "selector": "a.title", "attr": "href"}],
            "pagination": {"mode": "more_button", "more_button_selector": "button.btn_more", "max_pages": 3, "wait_ms": 200}}
    job = (await app_client.post("/api/agent/plan", json={"spec": spec})).json()
    await app_client.post(f"/api/jobs/{job['id']}/approve")
    await get_bus().drain()
    j = (await app_client.get(f"/api/jobs/{job['id']}")).json()
    assert j["status"] == "SUCCEEDED", j["error"]
    assert j["item_count"] == 120
    exp = await app_client.get(f"/api/jobs/{job['id']}/export")
    rows = list(csv.reader(io.StringIO(exp.content.decode("utf-8-sig"))))
    assert len(rows) == 121 and rows[0][:2] == ["title", "link"]


async def test_ssrf_guard_blocks_private_and_non_http(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "crawler_block_private_ips", True)
    for bad in ("http://127.0.0.1:9/x", "http://localhost/x", "file:///etc/passwd"):
        with pytest.raises(CrawlPolicyError):
            await check_allowed(bad)
