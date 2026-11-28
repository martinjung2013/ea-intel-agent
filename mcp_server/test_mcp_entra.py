"""MCP HTTP 인증 — Entra 앱 토큰 모드 (G-I1, DEC-43).

Azure에서는 RFC 챗봇이 관리 ID로 받은 Entra 토큰(대상 = EA MCP 앱, 앱 역할 `rag.read`)으로 부른다.
공유 Bearer 토큰 모드(`MCP_AUTH_MODE=token`, 기본)는 로컬용으로 그대로 둔다. 서명 키는 시험마다 메모리에서 만든다.
"""
import time

import entra_auth
import jwt
import pytest
import server
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient

TID = "00000000-0000-0000-0000-0000000000aa"
AUD = "00000000-0000-0000-0000-0000000000bb"
ISS = f"https://login.microsoftonline.com/{TID}/v2.0"
INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
HDR = {"Accept": "application/json, text/event-stream"}

_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_other = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _token(key=_key, **over):
    now = int(time.time())
    claims = {"iss": ISS, "aud": AUD, "iat": now, "nbf": now - 5, "exp": now + 600, "roles": ["rag.read"],
              "oid": "11111111-1111-1111-1111-111111111111", "idtyp": "app", "ver": "2.0"}
    claims.update(over)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("MCP_AUTH_MODE", "entra")
    monkeypatch.setenv("ENTRA_TENANT_ID", TID)
    monkeypatch.setenv("MCP_ENTRA_AUDIENCE", AUD)
    monkeypatch.setenv("MCP_REQUIRED_ROLE", "rag.read")
    monkeypatch.delenv("MCP_AUTH_TOKEN", raising=False)
    monkeypatch.setattr(entra_auth.EntraVerifier, "_signing_key", lambda self, token: _key.public_key())
    with TestClient(server.build_http_app("127.0.0.1"), base_url="http://127.0.0.1:8765") as c:
        yield c


def _post(c, token=None):
    h = {**HDR, **({"Authorization": f"Bearer {token}"} if token else {})}
    return c.post("/mcp", json=INIT, headers=h)


def test_gi1_valid_managed_identity_token_is_accepted(client):
    assert _post(client, _token()).status_code == 200


@pytest.mark.parametrize("bad", [
    {"aud": "api://someone-else"},
    {"iss": f"https://sts.windows.net/{TID}/"},  # v1 발급자는 받지 않는다
    {"exp": int(time.time()) - 60},
    {"nbf": int(time.time()) + 600},
])
def test_gi1_invalid_claims_are_401(client, bad):
    assert _post(client, _token(**bad)).status_code == 401


def test_gi1_missing_role_is_403(client):
    assert _post(client, _token(roles=["other.role"])).status_code == 403
    assert _post(client, _token(roles=None)).status_code == 403


def test_gi1_wrong_signature_and_hs256_are_401(client):
    assert _post(client, _token(key=_other)).status_code == 401
    forged = jwt.encode({"iss": ISS, "aud": AUD, "exp": int(time.time()) + 600, "roles": ["rag.read"]},
                        "test-only-shared-secret-32-bytes-long", algorithm="HS256")
    assert _post(client, forged).status_code == 401
    assert _post(client, None).status_code == 401


def test_gi1_entra_mode_refuses_to_start_without_settings(monkeypatch):
    monkeypatch.setenv("MCP_AUTH_MODE", "entra")
    monkeypatch.delenv("ENTRA_TENANT_ID", raising=False)
    monkeypatch.delenv("MCP_ENTRA_AUDIENCE", raising=False)
    with pytest.raises(SystemExit):
        server.build_http_app("127.0.0.1")
