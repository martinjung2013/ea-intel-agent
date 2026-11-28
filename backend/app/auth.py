"""사용자 본인 확인(로그인)·세션·권한.

- 비밀번호: PBKDF2-HMAC-SHA256(60만 회) + 사용자별 솔트. 평문 저장·로그 금지
- 세션: 불투명 토큰을 HttpOnly·SameSite=Strict 쿠키로 전달, 서버(Redis)에는 토큰의 SHA-256만 키로 저장
- 유휴 만료: 사용자 요청마다 TTL을 20분으로 연장(슬라이딩). 화면 자동 폴링(X-Background-Poll: 1)은 연장하지 않아
  "사용자가 20분간 아무 작업도 하지 않으면" 세션이 종료된다. 활동이 있어도 최대 8시간 후 재로그인
- 로그인 실패 5회 → 15분 잠금
- 규칙 엔진 모드(LLM 키 없음): 수집 계획·미리보기·승인·실행은 로그인으로 본인 확인된 사용자만 가능(API 키 불가)
- 운영에서 SSO(OIDC)로 바꿀 때는 login()만 IdP 콜백으로 교체하고 세션·권한 계층은 그대로 쓴다
"""
import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, Request, status

from app.config import get_settings
from app.infra.cache import get_cache

COOKIE_NAME = "ea_session"
ROLES = ("admin", "analyst", "viewer")
_ITER = 600_000


@dataclass(frozen=True)
class Principal:
    kind: str  # user | service | anonymous
    name: str
    role: str  # admin | analyst | viewer | service

    @property
    def is_user(self) -> bool:
        return self.kind == "user"


# ---------- 비밀번호 ----------
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITER)
    return f"pbkdf2_sha256${_ITER}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_b64, hash_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(dk, base64.b64decode(hash_b64))
    except (ValueError, TypeError):
        return False


_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))  # 없는 사용자도 같은 시간 소요(계정 존재 추측 방지)


def validate_password_policy(password: str) -> None:
    if len(password) < 12 or password.isalpha() or password.isdigit():
        raise ValueError("비밀번호는 12자 이상이며 문자와 숫자/기호를 함께 포함해야 합니다")


# ---------- 세션 ----------
def _key(token: str) -> str:
    return "session:" + hashlib.sha256(token.encode()).hexdigest()


async def create_session(user_id: str, username: str, role: str) -> str:
    token = secrets.token_urlsafe(32)
    data = {"uid": user_id, "username": username, "role": role, "iat": int(time.time())}
    await get_cache().set(_key(token), json.dumps(data), ttl=get_settings().session_idle_ttl_sec)
    return token


async def load_session(token: str, touch: bool) -> dict | None:
    s = get_settings()
    cache = get_cache()
    raw = await cache.get(_key(token))
    if raw is None:
        return None
    data = json.loads(raw)
    if time.time() - data["iat"] > s.session_max_age_sec:
        await cache.delete(_key(token))
        return None
    if touch:
        await cache.expire(_key(token), s.session_idle_ttl_sec)
    return data


async def destroy_session(token: str) -> None:
    await get_cache().delete(_key(token))


# ---------- 로그인 잠금 ----------
async def register_failure(username: str) -> int:
    s = get_settings()
    return await get_cache().incr(f"login:fail:{username.lower()}", s.login_lockout_sec)


async def is_locked(username: str) -> bool:
    raw = await get_cache().get(f"login:fail:{username.lower()}")
    return raw is not None and int(raw) >= get_settings().login_max_failures


async def clear_failures(username: str) -> None:
    await get_cache().delete(f"login:fail:{username.lower()}")


# ---------- 요청 주체 판별 ----------
async def resolve_principal(request: Request, x_api_key: str | None, background: bool) -> Principal | None:
    s = get_settings()
    token = request.cookies.get(COOKIE_NAME)
    if token:
        data = await load_session(token, touch=not background)
        if data:
            return Principal("user", data["username"], data["role"])
    if s.api_key and x_api_key and hmac.compare_digest(x_api_key, s.api_key):
        return Principal("service", "api-key", "service")
    if s.api_key_readonly and x_api_key and hmac.compare_digest(x_api_key, s.api_key_readonly):
        return Principal("service", "api-key-ro", "viewer")  # 챗봇 경로 읽기 전용(G-I4): 운영자·실행 API는 403
    if not s.auth_required:
        return Principal("anonymous", "anonymous", "admin")
    return None


async def require_principal(
    request: Request,
    x_api_key: str | None = Header(default=None),
    x_background_poll: str | None = Header(default=None),
) -> Principal:
    cached = getattr(request.state, "principal", None)
    if cached:
        return cached
    p = await resolve_principal(request, x_api_key, background=x_background_poll == "1")
    if p is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "로그인이 필요합니다. 20분 동안 사용하지 않으면 세션이 자동 종료됩니다.")
    request.state.principal = p
    return p


async def require_operator(p: Principal = Depends(require_principal)) -> Principal:
    """설정 변경(규칙·소스·이해관계자·알림 확인): 관리자/분석가 또는 서비스 계정."""
    if p.role not in ("admin", "analyst", "service"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "조회 전용 계정입니다")
    return p


async def require_execution(p: Principal = Depends(require_operator)) -> Principal:
    """수집 실행 계열(계획·미리보기·승인·즉시 실행·소스 등록).

    LLM 키가 없는 규칙 엔진 모드는 판단 품질이 낮아 사람의 검토 책임이 커지므로,
    로그인으로 본인 확인된 사용자만 허용한다(API 키·익명 불가).
    """
    s = get_settings()
    if not s.llm_enabled and s.rule_mode_requires_user and not p.is_user:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "LLM 키가 없는 규칙 엔진 모드에서는 로그인으로 본인 확인된 사용자만 수집을 실행할 수 있습니다")
    return p


async def require_admin(p: Principal = Depends(require_principal)) -> Principal:
    if p.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "관리자만 가능합니다")
    return p
