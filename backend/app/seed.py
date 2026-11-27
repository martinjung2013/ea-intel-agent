"""초기 데이터: 4대 Use Case 기준 기본 알림 규칙·이해관계자 예시. 이미 있으면 건너뛴다(멱등)."""
import logging

from sqlalchemy import func, select

from app.auth import hash_password, validate_password_policy
from app.config import get_settings
from app.db import SessionLocal
from app.models import AlertRule, Stakeholder, User

log = logging.getLogger(__name__)

DEFAULT_RULES = [
    dict(name="규제 입법 동향(핵심)", keywords=["개정안", "발의", "입법예고", "시행령", "과징금"], use_case="POLICY",
         min_impact=40, severity="HIGH", channels=["ui", "slack"]),
    dict(name="공급망·통상 리스크", keywords=["관세", "공급망", "수출규제", "제재", "실사법"], use_case="GEO_RISK",
         min_impact=40, severity="HIGH", channels=["ui", "slack"]),
    dict(name="부정 여론 급등", keywords=[], use_case="MEDIA", min_impact=60, negative_only=True,
         severity="CRITICAL", channels=["ui", "slack", "telegram"]),
    dict(name="이해관계자 발언 모니터링", keywords=["의원", "장관", "청문회"], use_case="STAKEHOLDER",
         min_impact=30, severity="MEDIUM", channels=["ui"]),
]

# 주제별 기본 규칙: 기존 배포 DB에도 이름 기준으로 1회 추가된다
TOPIC_RULES = [
    dict(name="부동산 정책·세제 동향", keywords=["부동산", "분양가", "재건축", "재개발", "주택담보대출", "LTV", "DSR",
                                          "종부세", "양도세", "공시가격", "전세", "청약", "토지거래허가"],
         use_case=None, min_impact=30, severity="HIGH", channels=["ui", "slack"]),
]

# 실명 대신 직함 기반 예시(운영 시 대외협력팀이 실제 명단으로 교체)
DEFAULT_STAKEHOLDERS = [
    dict(name="산업통상위원장", category="국회의원", organization="국회 산업통상자원중소벤처기업위원회", stance="NEUTRAL",
         influence=90, interests=["산업정책", "에너지", "통상"]),
    dict(name="공정거래위원장", category="정부", organization="공정거래위원회", stance="NEUTRAL", influence=85,
         interests=["플랫폼 규제", "하도급"]),
    dict(name="산업부 장관", category="정부", organization="산업통상자원부", stance="SUPPORT", influence=95,
         interests=["공급망", "수출"]),
    dict(name="경제정의실천시민연합", category="시민단체", organization="경실련", stance="OPPOSE", influence=60,
         interests=["재벌개혁", "소비자보호"]),
]


async def seed() -> None:
    async with SessionLocal() as db:
        if not await db.scalar(select(func.count()).select_from(AlertRule)):
            db.add_all(AlertRule(**r) for r in DEFAULT_RULES)
        if not await db.scalar(select(func.count()).select_from(Stakeholder)):
            db.add_all(Stakeholder(**s) for s in DEFAULT_STAKEHOLDERS)
        names = set((await db.scalars(select(AlertRule.name))).all())
        db.add_all(AlertRule(**r) for r in TOPIC_RULES if r["name"] not in names)
        await db.commit()
    await _bootstrap_admin()


async def _bootstrap_admin() -> None:
    """사용자가 한 명도 없을 때만 ADMIN_USERNAME/ADMIN_PASSWORD(환경변수)로 관리자 생성."""
    s = get_settings()
    async with SessionLocal() as db:
        if await db.scalar(select(func.count()).select_from(User)):
            return
        if not (s.admin_username and s.admin_password):
            log.warning("로그인 가능한 사용자가 없습니다. ADMIN_USERNAME/ADMIN_PASSWORD를 설정하거나 "
                        "'python -m app.cli create-user'로 관리자를 만드세요.")
            return
        validate_password_policy(s.admin_password)
        db.add(User(username=s.admin_username, display_name="관리자", role="admin",
                    password_hash=hash_password(s.admin_password)))
        await db.commit()
        log.info("관리자 계정 생성: %s", s.admin_username)
