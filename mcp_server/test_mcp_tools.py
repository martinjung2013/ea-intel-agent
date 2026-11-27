"""MCP 서버 스모크 테스트: 도구 등록 목록과 approve 안전장치(confirm) 확인. 백엔드 호출 없음."""
import asyncio

import server


def test_tools_registered_and_guard():
    async def run():
        tools = {t.name for t in await server.mcp.list_tools()}
        assert {"dashboard_summary", "search_documents", "list_alerts", "plan_crawl", "approve_crawl",
                "job_status", "analyze_text", "stakeholder_network", "ask_realestate"} <= tools
        res = await server.approve_crawl(job_id="x", confirm=False)
        assert res["executed"] is False

    asyncio.run(run())


def test_http_requires_bearer_token(monkeypatch):
    from starlette.testclient import TestClient

    monkeypatch.setenv("MCP_AUTH_TOKEN", "test-only-token")
    with TestClient(server.build_http_app("127.0.0.1"), base_url="http://127.0.0.1:8765") as c:
        init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
        hdr = {"Accept": "application/json, text/event-stream"}
        assert c.post("/mcp", json=init, headers=hdr).status_code == 401
        assert c.post("/mcp", json=init, headers={**hdr, "Authorization": "Bearer wrong"}).status_code == 401
        assert c.post("/mcp", json=init, headers={**hdr, "Authorization": "Bearer test-only-token"}).status_code == 200


def test_http_refuses_to_start_without_token(monkeypatch):
    import pytest

    monkeypatch.delenv("MCP_AUTH_TOKEN", raising=False)
    with pytest.raises(SystemExit):
        server.build_http_app("127.0.0.1")
