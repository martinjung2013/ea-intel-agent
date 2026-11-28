"""E2E — 배포 환경 검증 (DEC-43). Azure Container Apps 환경 안의 Job(`ea-e2e`)에서 실행한다. 로컬 스택에서도 돈다.

  Azure: az containerapp job start -n <prefix>-e2e -g <rg>   (infra/azure/scripts/ea-verify.ps1이 실행·판정)
  로컬 : docker exec -i ea-intel-mcp-1 python - < e2e/azure_e2e.py

환경변수(값은 출력하지 않는다)
  EA_API_BASE · EA_MCP_URL · EA_WEB_URL          대상 주소(Azure는 환경 내부 FQDN)
  EA_E2E_AUTH = token | entra                      MCP 인증: token=MCP_AUTH_TOKEN, entra=관리 ID 토큰(IDENTITY_ENDPOINT)
  EA_MCP_RESOURCE                                  entra일 때 토큰 대상(EA MCP 앱 ID URI)
  EA_API_KEY_RO                                    읽기 전용 키(G-I4). 없으면 해당 항목 N/A
  EA_E2E_STRICT=1                                  Azure 판정 모드: N/A도 실패로 본다
실패(또는 STRICT에서 N/A)가 하나라도 있으면 종료 코드 1.
"""
import json
import os
import urllib.parse

import httpx

API = os.environ.get("EA_API_BASE", "http://api:8000").rstrip("/")
MCP = os.environ.get("EA_MCP_URL", "http://127.0.0.1:8765/mcp")
WEB = os.environ.get("EA_WEB_URL", "http://web:8080").rstrip("/")
MODE = os.environ.get("EA_E2E_AUTH", "token")
STRICT = os.environ.get("EA_E2E_STRICT") == "1"
RO = os.environ.get("EA_API_KEY_RO", "")
results: list[dict] = []


def rec(rid: str, ok: bool | None, detail: object) -> None:
    results.append({"id": rid, "ok": ok, "detail": detail})  # ok=None → N/A


def mcp_token(c: httpx.Client) -> str:
    if MODE == "token":
        return os.environ["MCP_AUTH_TOKEN"]
    # Container Apps 관리 ID 엔드포인트(IDENTITY_ENDPOINT·IDENTITY_HEADER)
    q = urllib.parse.urlencode({"resource": os.environ["EA_MCP_RESOURCE"], "api-version": "2019-08-01",
                                **({"client_id": os.environ["AZURE_CLIENT_ID"]} if os.environ.get("AZURE_CLIENT_ID") else {})})
    r = c.get(f"{os.environ['IDENTITY_ENDPOINT']}?{q}", headers={"X-IDENTITY-HEADER": os.environ["IDENTITY_HEADER"]})
    r.raise_for_status()
    return r.json()["access_token"]


def rpc(c: httpx.Client, token: str | None, sid: str | None, mid: int | None, method: str, params: dict):
    h = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
         "MCP-Protocol-Version": "2025-06-18"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    if sid:
        h["Mcp-Session-Id"] = sid
    body = {"jsonrpc": "2.0", "method": method, "params": params, **({"id": mid} if mid is not None else {})}
    r = c.post(MCP, headers=h, json=body)
    data = None
    if r.headers.get("content-type", "").startswith("text/event-stream"):
        for line in r.text.splitlines():
            if line.startswith("data:"):
                data = json.loads(line[5:])
    elif r.content:
        try:
            data = r.json()
        except ValueError:
            data = None
    return r, data


with httpx.Client(timeout=60) as c:
    # Z1 API 준비 상태(DB·캐시·버스)
    r = c.get(f"{API}/ready")
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    rec("Z1 API /ready(DB·캐시·버스)", r.status_code == 200 and body.get("db") is True and body.get("cache") is True,
        {"status": r.status_code, "bus": body.get("bus")})
    # Z2 웹 SPA·보안 헤더
    r = c.get(f"{WEB}/login")
    rec("Z2 web /login · CSP · X-Frame-Options", r.status_code == 200
        and "frame-ancestors 'none'" in r.headers.get("content-security-policy", "")
        and r.headers.get("x-frame-options") == "DENY", r.status_code)
    # Z3 MCP 인증 경계
    r, _ = rpc(c, None, None, 1, "initialize", {})
    rec("Z3 MCP 토큰 없음 → 401", r.status_code == 401, r.status_code)
    if MODE == "entra":
        r, _ = rpc(c, "not-a-jwt", None, 1, "initialize", {})
        rec("Z3b MCP 위조 토큰 → 401", r.status_code == 401, r.status_code)
    tok = mcp_token(c)
    r, d = rpc(c, tok, None, 1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                                "clientInfo": {"name": "ea-e2e", "version": "1"}})
    sid = r.headers.get("mcp-session-id")
    rec(f"Z4 MCP initialize({MODE})", r.status_code == 200 and bool(d and "result" in d), r.status_code)
    rpc(c, tok, sid, None, "notifications/initialized", {})
    _, d = rpc(c, tok, sid, 2, "tools/list", {})
    names = {t["name"] for t in (d or {}).get("result", {}).get("tools", [])}
    rec("Z5 tools/list에 ask_realestate", "ask_realestate" in names, len(names))

    def ask(mid: int, q: str):
        _, d = rpc(c, tok, sid, mid, "tools/call", {"name": "ask_realestate", "arguments": {"question": q}})
        res = (d or {}).get("result", {})
        if res.get("isError") or not res:
            return None
        return res.get("structuredContent") or json.loads(res["content"][0]["text"])

    out = ask(3, "주택담보대출 스트레스 DSR 규제 소식 알려줘")
    keys = {"answer", "grounded", "confidence", "abstained", "official_used", "data_classification",
            "untrusted_fields", "citations", "query_id"}
    rec("Z6 ask_realestate 계약(MCP→API→DB)", out is not None and keys <= out.keys()
        and out["data_classification"] == "public", None if out is None else sorted(keys - out.keys()))
    out = ask(4, "arn:aws:ec2:ap-northeast-2:123456789012:instance/i-0123456789abcdef0 근처 시세는?")
    rec("Z7 내부 식별자 질의 → rejected", out is not None and out.get("rejected") is True
        and "arn:aws" not in json.dumps(out, ensure_ascii=False), None if out is None else out.get("rejected"))

    # Z8~Z9 읽기 전용 키(G-I4)
    if RO:
        h = {"X-API-Key": RO}
        a = c.post(f"{API}/api/rag/ask", headers=h, json={"question": "주담대 스트레스 금리는?"})
        b = c.post(f"{API}/api/rag/reindex", headers=h)
        rec("Z8 읽기 전용 키 질의 200", a.status_code == 200, a.status_code)
        rec("Z9 읽기 전용 키 운영자 API 403", b.status_code == 403, b.status_code)
        q = c.get(f"{API}/api/rag/queries", headers=h, params={"limit": 50})
        rec("Z10 질의 이력 저장(DB) · 거부 원문 미저장", q.status_code == 200
            and any(x["question"].startswith("주택담보대출 스트레스") for x in q.json())
            and not any("arn:aws" in x["question"] for x in q.json()), q.status_code)
        cfg = c.get(f"{API}/api/rag/configs", headers=h)
        active = [x for x in (cfg.json() if cfg.status_code == 200 else []) if x.get("status") == "ACTIVE"]
        # 배포 이력(models.rag_config_version)에 쓰는 정보 항목: 활성 RAG 설정 버전
        rec("Z11 활성 RAG 설정 버전(배포 이력용)", bool(active), {"rag_config_version": active[0]["version"] if active else None})
    else:
        for rid in ("Z8 읽기 전용 키 질의 200", "Z9 읽기 전용 키 운영자 API 403", "Z10 질의 이력 저장(DB)",
                    "Z11 활성 RAG 설정 버전(배포 이력용)"):
            rec(rid, None, "EA_API_KEY_RO 미설정")

print(json.dumps(results, ensure_ascii=False, indent=1))
failed = [x for x in results if x["ok"] is False or (STRICT and x["ok"] is None)]
na = [x for x in results if x["ok"] is None]
print(f"SUMMARY pass={sum(1 for x in results if x['ok'])} fail={len(failed)} na={len(na)} strict={STRICT}")
raise SystemExit(1 if failed else 0)
