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


def test_ask_realestate_contract_for_chatbot(monkeypatch):
    """RFC 챗봇이 쓰는 도구 계약(DEC-42): 근거 판정·분류·비신뢰 필드를 그대로 전달한다. 백엔드 호출은 대역."""
    backend = {"query_id": "q1", "answer": "A [1]", "grounded": True, "confidence": 0.8, "abstained": False,
               "official_used": True, "data_classification": "public",
               "untrusted_fields": ["answer", "citations[].title", "citations[].snippet"],
               "citations": [{"n": 1, "document_id": "official:molit_apt_trade", "title": "T", "url": None,
                              "snippet": "S", "score": 1.0, "collected_at": None, "quality": None}]}

    async def fake_call(method, path, **kw):
        assert (method, path) == ("POST", "/api/rag/ask")
        return backend

    monkeypatch.setattr(server, "_call", fake_call)
    out = asyncio.run(server.ask_realestate(question="강남구 아파트 매매가는?"))
    assert {"answer", "grounded", "confidence", "abstained", "official_used", "data_classification",
            "untrusted_fields", "citations", "query_id"} <= out.keys()
    assert out["data_classification"] == "public" and out["untrusted_fields"] == backend["untrusted_fields"]
    assert out["citations"][0]["document_id"] == "official:molit_apt_trade"


def test_ask_realestate_rejection_is_explained(monkeypatch):
    """내부 식별자 질문(백엔드 422)은 가려진 도구 오류가 아니라 사유가 있는 거부 결과로 돌려준다(DEC-42 R7)."""
    async def fake_call(method, path, **kw):
        raise server.ApiError(422, '{"detail":"내부 시스템 식별자(클라우드 리소스 ID·IP 등)가 포함된 질문은 받을 수 없습니다."}')

    monkeypatch.setattr(server, "_call", fake_call)
    out = asyncio.run(server.ask_realestate(question="x"))
    assert out["rejected"] is True and "내부 시스템 식별자" in out["message"]
    assert out["data_classification"] == "public" and out["citations"] == []
