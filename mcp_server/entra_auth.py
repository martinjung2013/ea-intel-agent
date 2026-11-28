"""MCP HTTP 전송용 Entra 앱 토큰 검증 (G-I1, DEC-43).

RFC 챗봇은 관리 ID로 EA MCP 앱(대상) 토큰을 받아 `Authorization: Bearer`로 보낸다. 이 미들웨어는
- RS256 서명(테넌트 JWKS), 발급자 `https://login.microsoftonline.com/<tenant>/v2.0`(v1 발급자 거부)
- 대상(`aud`) = `MCP_ENTRA_AUDIENCE`(쉼표로 여러 값: 앱 클라이언트 ID·앱 ID URI), `exp`·`nbf`
- 앱 역할 `MCP_REQUIRED_ROLE`(기본 `rag.read`)
을 확인한다. 서명·클레임 오류는 401, 역할 없음은 403. 토큰·클레임 값은 로그에 남기지 않는다.
"""
import json
from typing import Any

import jwt

_JWKS = "https://login.microsoftonline.com/{tid}/discovery/v2.0/keys"


class EntraVerifier:
    def __init__(self, tenant_id: str, audiences: list[str], required_role: str) -> None:
        self.issuer = f"https://login.microsoftonline.com/{tenant_id}/v2.0"
        self.audiences = audiences
        self.required_role = required_role
        self._jwks = jwt.PyJWKClient(_JWKS.format(tid=tenant_id), cache_keys=True, lifespan=3600, timeout=5)

    def _signing_key(self, token: str) -> Any:
        return self._jwks.get_signing_key_from_jwt(token).key

    def verify(self, token: str) -> int:
        """허용이면 200, 서명·클레임 오류 401, 역할 없음 403."""
        try:
            claims = jwt.decode(token, self._signing_key(token), algorithms=["RS256"], audience=self.audiences,
                                issuer=self.issuer, options={"require": ["exp", "iss", "aud"]}, leeway=30)
        except (jwt.PyJWTError, ValueError):
            return 401
        roles = claims.get("roles") or []
        return 200 if isinstance(roles, list) and self.required_role in roles else 403


class EntraAuth:
    """ASGI 미들웨어: HTTP 요청마다 Entra 토큰을 확인한다."""

    def __init__(self, app: Any, verifier: EntraVerifier) -> None:
        self.app, self.verifier = app, verifier

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            auth = dict(scope.get("headers") or []).get(b"authorization", b"").decode("latin-1")
            status = self.verifier.verify(auth[7:]) if auth.startswith("Bearer ") else 401
            if status != 200:
                body = json.dumps({"error": "unauthorized" if status == 401 else "forbidden"}).encode()
                await send({"type": "http.response.start", "status": status,
                            "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)
