"""E2E — 웹 UI 경로 (DEC-42). 브라우저(Chromium 헤드리스) → nginx(web) → ea-intel API.

실제 기동 스택을 대상으로 한다. 스택이 없으면 건너뛰지 않고 실패한다.
  EA_WEB_URL=http://127.0.0.1:<WEB_PORT> backend/.venv/Scripts/python -m pytest -q e2e/test_e2e_web.py
로그인이 필요한 화면은 다루지 않는다(운영자 비밀번호를 시험에 쓰지 않는다). 인증 경계와 보안 헤더만 본다.
"""
import os

import pytest
from playwright.sync_api import sync_playwright

WEB = os.environ.get("EA_WEB_URL", "").rstrip("/")


@pytest.fixture(scope="module")
def browser():
    assert WEB, "EA_WEB_URL을 지정한다(예: http://127.0.0.1:18080). 8080은 다른 k3d 클러스터가 쓸 수 있다"
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        yield b
        b.close()


def test_w1_protected_page_redirects_to_login(browser):
    page = browser.new_page()
    resp = page.goto(f"{WEB}/rag")
    assert resp is not None and resp.status == 200
    page.wait_for_url("**/login**", timeout=10_000)
    assert "로그인" in page.title() or page.locator("input[type=password]").count() == 1


def test_w2_security_headers_on_spa(browser):
    page = browser.new_page()
    h = page.goto(f"{WEB}/login").headers
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["x-frame-options"] == "DENY" and h["x-content-type-options"] == "nosniff"


def test_w3_rag_api_requires_auth_through_proxy(browser):
    ctx = browser.new_context()
    r = ctx.request.post(f"{WEB}/api/rag/ask", data={"question": "강남구 아파트 매매가는?"})
    assert r.status == 401
    assert ctx.request.get(f"{WEB}/health").status == 200
