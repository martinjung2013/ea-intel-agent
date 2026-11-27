"""보안·인증 테스트: 로그인(본인 확인), 20분 유휴 세션 만료(TTL), 권한, 규칙 엔진 모드 게이트,
부동산 주제, XSS·CSV 주입·SSRF 리다이렉트 차단."""
import asyncio
import csv
import io

import httpx
import pytest
from conftest import ADMIN
from fastapi import HTTPException

from app.auth import Principal, require_execution
from app.config import get_settings
from app.crawler.policy import CrawlPolicyError
from app.infra.bus import get_bus

SPEC = {"render": "static", "use_case": "MEDIA",
        "fields": [{"name": "title", "selector": "a.title"}, {"name": "link", "selector": "a.title", "attr": "href"}]}


async def _login(client, username, password):
    return await client.post("/api/auth/login", json={"username": username, "password": password})


# ---------- 인증·세션 ----------
async def test_login_required_and_public_endpoints(anon_client):
    assert (await anon_client.get("/api/meta")).status_code == 200
    assert (await anon_client.get("/health")).status_code == 200
    r = await anon_client.get("/api/jobs")
    assert r.status_code == 401 and "20분" in r.json()["detail"]
    assert (await anon_client.post("/api/agent/plan", json={"request": "x"})).status_code == 401

    r = await _login(anon_client, *ADMIN)
    assert r.status_code == 200 and r.json()["idle_ttl_sec"] == 1200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    me = (await anon_client.get("/api/auth/me")).json()
    assert me["username"] == "admin" and me["can_execute"] is True

    assert (await anon_client.post("/api/auth/logout")).status_code == 204
    assert (await anon_client.get("/api/jobs")).status_code == 401


async def test_login_lockout_after_failures(anon_client):
    from app.auth import clear_failures

    for _ in range(5):
        assert (await _login(anon_client, "admin", "wrong-password-1")).status_code == 401
    r = await _login(anon_client, *ADMIN)  # 올바른 비밀번호여도 잠금
    assert r.status_code == 429
    await clear_failures("admin")


async def test_idle_session_expires_and_background_polls_do_not_extend(anon_client, monkeypatch):
    """유휴 TTL(운영 20분)을 테스트에서는 2초로 줄여 동작 원리 검증."""
    monkeypatch.setattr(get_settings(), "session_idle_ttl_sec", 2)
    assert (await _login(anon_client, *ADMIN)).status_code == 200
    await asyncio.sleep(1.2)
    assert (await anon_client.get("/api/jobs")).status_code == 200  # 사용자 활동 → TTL 2초로 연장
    await asyncio.sleep(1.2)
    assert (await anon_client.get("/api/jobs", headers={"X-Background-Poll": "1"})).status_code == 200  # 연장 안 함
    await asyncio.sleep(1.2)
    r = await anon_client.get("/api/jobs", headers={"X-Background-Poll": "1"})
    assert r.status_code == 401  # 마지막 사용자 활동 후 2초 초과 → 세션 종료


async def test_session_absolute_max_age(anon_client, monkeypatch):
    assert (await _login(anon_client, *ADMIN)).status_code == 200
    monkeypatch.setattr(get_settings(), "session_max_age_sec", -1)
    assert (await anon_client.get("/api/jobs")).status_code == 401


# ---------- 권한 ----------
async def test_viewer_is_read_only_and_password_policy(app_client):
    weak = {"username": "viewer1", "display_name": "열람자", "role": "viewer", "password": "short"}
    assert (await app_client.post("/api/auth/users", json=weak)).status_code == 422
    ok = {**weak, "password": "Viewer-Pass-2026"}
    assert (await app_client.post("/api/auth/users", json=ok)).status_code == 201

    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as v:
        assert (await _login(v, "viewer1", "Viewer-Pass-2026")).status_code == 200
        assert (await v.get("/api/documents")).status_code == 200
        assert (await v.post("/api/agent/plan", json={"request": "x"})).status_code == 403
        assert (await v.post("/api/alert-rules", json={"name": "x"})).status_code == 403
        assert (await v.get("/api/auth/users")).status_code == 403
        assert (await v.get("/api/auth/me")).json()["can_execute"] is False


async def test_rule_mode_requires_logged_in_user(monkeypatch):
    s = get_settings()
    svc = Principal("service", "api-key", "service")
    user = Principal("user", "kim", "analyst")
    monkeypatch.setattr(s, "anthropic_api_key", "")  # 규칙 엔진 모드
    with pytest.raises(HTTPException) as e:
        await require_execution(svc)
    assert e.value.status_code == 403 and "본인 확인" in e.value.detail
    assert await require_execution(user) == user
    monkeypatch.setattr(s, "anthropic_api_key", "sk-test-not-real")  # LLM 모드 → 서비스 계정 허용
    assert await require_execution(svc) == svc


async def test_api_key_can_read_but_not_execute_in_rule_mode(anon_client, monkeypatch):
    monkeypatch.setattr(get_settings(), "api_key", "svc-test-key")
    h = {"X-API-Key": "svc-test-key"}
    assert (await anon_client.get("/api/documents", headers=h)).status_code == 200
    r = await anon_client.post("/api/agent/plan", json={"request": "x"}, headers=h)
    assert r.status_code == 403
    assert (await anon_client.get("/api/documents", headers={"X-API-Key": "wrong"})).status_code == 401


# ---------- 부동산 주제 ----------
async def test_real_estate_topic_detection_alert_and_source(app_client, site):
    spec = {**SPEC, "url": f"{site}/realestate", "item_selector": "li.news_item",
            "fields": [{"name": "title", "selector": "a.title"}, {"name": "link", "selector": "a.title", "attr": "href"}]}
    job = (await app_client.post("/api/agent/plan", json={"spec": spec})).json()
    await app_client.post(f"/api/jobs/{job['id']}/approve")
    await get_bus().drain()
    docs = (await app_client.get("/api/documents", params={"job_id": job["id"], "topic": "REAL_ESTATE"})).json()
    assert docs["total"] == 2  # 아파트·전세·재건축 / 주담대·DSR — 축구 기사는 제외
    alerts = (await app_client.get("/api/alerts", params={"status": "OPEN", "limit": 200})).json()["items"]
    assert any("부동산 정책·세제 동향" in a["message"] for a in alerts)
    dash = (await app_client.get("/api/dashboard/summary")).json()
    assert dash["topics"]["REAL_ESTATE"]["count"] >= 2 and dash["topics"]["REAL_ESTATE"]["label"] == "부동산"

    src = await app_client.post("/api/sources", json={"name": "부동산 정책 뉴스", "use_case": "POLICY",
                                                       "topic": "REAL_ESTATE", "spec": spec,
                                                       "schedule_cron": "0 */6 * * *"})
    assert src.status_code == 201 and src.json()["topic"] == "REAL_ESTATE"
    assert src.json()["spec"]["topic"] == "REAL_ESTATE"
    listed = (await app_client.get("/api/sources", params={"topic": "REAL_ESTATE"})).json()
    assert [s["name"] for s in listed] == ["부동산 정책 뉴스"]
    bad = await app_client.post("/api/sources", json={"name": "x", "use_case": "POLICY", "topic": "UNKNOWN", "spec": spec})
    assert bad.status_code == 422
    assert (await app_client.get("/api/meta")).json()["topics"]["REAL_ESTATE"] == "부동산"


# ---------- XSS·CSV 주입·SSRF ----------
async def test_javascript_links_dropped_and_csv_formula_escaped(app_client, site):
    spec = {**SPEC, "url": f"{site}/xss", "item_selector": "li.news_item",
            "fields": [{"name": "title", "selector": "a.title"},
                       {"name": "link", "selector": "a.title", "attr": "href", "required": False}]}
    job = (await app_client.post("/api/agent/plan", json={"spec": spec})).json()
    await app_client.post(f"/api/jobs/{job['id']}/approve")
    await get_bus().drain()
    docs = (await app_client.get("/api/documents", params={"job_id": job["id"]})).json()["items"]
    assert all(not (d["url"] or "").startswith("javascript:") for d in docs)
    exp = await app_client.get(f"/api/jobs/{job['id']}/export")
    rows = list(csv.DictReader(io.StringIO(exp.content.decode("utf-8-sig"))))
    titles = {r["title"] for r in rows}
    assert "'=HYPERLINK(\"http://evil\",\"클릭\")" in titles
    assert all(not r["link"].startswith("javascript:") for r in rows)


async def test_redirect_to_internal_is_blocked(site, monkeypatch):
    from app.crawler import fetcher

    real = fetcher.check_allowed

    async def guarded(url):  # 테스트 픽스처(127.0.0.1)는 허용하되 리다이렉트 목적지(내부 관리자)는 차단
        if "internal-admin" in url:
            raise CrawlPolicyError("내부망 차단")
        await real(url)

    monkeypatch.setattr(fetcher, "check_allowed", guarded)
    with pytest.raises(CrawlPolicyError):
        await fetcher.fetch_static(f"{site}/redirect-internal")
