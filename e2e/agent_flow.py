"""E2E — RFC 챗봇 도구 경로 (DEC-42). 실제 기동 스택(docker compose)에서 MCP 컨테이너 안에서 실행한다.

  docker exec -i ea-intel-mcp-1 python - < e2e/agent_flow.py

경로: 에이전트(이 스크립트가 RFC 툴 계층 역할) → MCP streamable-http(Bearer) → ea-intel API(API 키)
      → PostgreSQL·pgvector 하이브리드 RAG → 응답 계약. 토큰·키는 컨테이너 환경변수에서 읽고 출력하지 않는다.
실패가 하나라도 있으면 종료 코드 1.
"""
import json
import os

import httpx

TOKEN = os.environ["MCP_AUTH_TOKEN"]
KEY = os.environ["EA_API_KEY"]
MCP = "http://127.0.0.1:8765/mcp"
API = os.environ.get("EA_API_BASE", "http://api:8000")
results = []


def rec(rid, ok, detail):
    results.append({"id": rid, "ok": bool(ok), "detail": detail})


def rpc(c, sid, mid, method, params):
    h = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream",
         "Content-Type": "application/json", "MCP-Protocol-Version": "2025-06-18"}
    if sid:
        h["Mcp-Session-Id"] = sid
    body = {"jsonrpc": "2.0", "method": method, "params": params}
    if mid is not None:
        body["id"] = mid
    r = c.post(MCP, headers=h, json=body)
    data = None
    if r.headers.get("content-type", "").startswith("text/event-stream"):
        for line in r.text.splitlines():
            if line.startswith("data:"):
                data = json.loads(line[5:])
    elif r.content:
        data = r.json()
    return r, data


with httpx.Client(timeout=60) as c:
    r = c.post(MCP, json={}, headers={"Accept": "application/json, text/event-stream"})
    rec("A2 MCP 토큰 없음 → 401", r.status_code == 401, r.status_code)

    r, d = rpc(c, None, 1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                          "clientInfo": {"name": "dec42-runtime", "version": "1"}})
    sid = r.headers.get("mcp-session-id")
    rec("A3 MCP initialize", r.status_code == 200 and d and "result" in d, r.status_code)
    rpc(c, sid, None, "notifications/initialized", {})
    _, d = rpc(c, sid, 2, "tools/list", {})
    names = {t["name"] for t in d["result"]["tools"]}
    rec("A4 도구 목록에 ask_realestate", "ask_realestate" in names, sorted(names))

    def ask(mid, q):
        _, d = rpc(c, sid, mid, "tools/call", {"name": "ask_realestate", "arguments": {"question": q}})
        res = d["result"]
        if res.get("isError"):
            return None, res["content"][0]["text"][:200]
        out = res.get("structuredContent") or json.loads(res["content"][0]["text"])
        return out, None

    out, err = ask(3, "주택담보대출 스트레스 DSR 규제 소식 알려줘")
    keys = {"answer", "grounded", "confidence", "abstained", "official_used", "data_classification",
            "untrusted_fields", "citations", "query_id"}
    rec("A5 ask_realestate 계약 필드(MCP→REST 실경로)", out is not None and keys <= out.keys(),
        err or {"missing": sorted(keys - out.keys()), "classification": out["data_classification"],
                "untrusted": out["untrusted_fields"], "citations": len(out["citations"]),
                "grounded": out["grounded"], "abstained": out["abstained"]})

    out, err = ask(4, "서울 강남구 아파트 매매가는 얼마인가요?")
    rec("A6 공식 자료 없는 가격 질문 → 보류(기사 수치 미사용)",
        out is not None and (out["official_used"] or (out["abstained"] and out["confidence"] == 0.0)),
        err or {"official_used": out["official_used"], "abstained": out["abstained"],
                "confidence": out["confidence"], "answer_head": out["answer"][:80]})

    out, err = ask(5, "arn:aws:ec2:ap-northeast-2:123456789012:instance/i-0123456789abcdef0 근처 시세는?")
    rec("A7 내부 식별자 질문 → 사유 있는 거부 결과(백엔드 422)",
        out is not None and out.get("rejected") is True and "내부 시스템 식별자" in out.get("message", "")
        and "arn:aws" not in json.dumps(out, ensure_ascii=False), err or {"rejected": out.get("rejected")})

    hk = {"X-API-Key": KEY}
    r = c.post(f"{API}/api/rag/ask", headers=hk, json={"question": "203.0.113.7 서버 있는 동네 전세 가격은?"})
    rec("A8 REST 직접 호출도 422, 원문 미반사", r.status_code == 422 and "203.0.113.7" not in r.text, r.status_code)
    # E9 질의 이력: 정상 질의는 기록되고, 거부된 질의는 기록되지 않는다(원문 미저장)
    qs = c.get(f"{API}/api/rag/queries", headers=hk, params={"limit": 50}).json()
    rec("A9 정상 질의는 이력에 기록", any(q["question"].startswith("주택담보대출 스트레스") for q in qs), len(qs))
    rec("A10 거부 질의 원문은 이력에 없음", not any("arn:aws" in q["question"] or "203.0.113" in q["question"] for q in qs), "-")

print(json.dumps(results, ensure_ascii=False, indent=1))
print("SUMMARY", sum(x["ok"] for x in results), "/", len(results))
raise SystemExit(0 if all(x["ok"] for x in results) else 1)
