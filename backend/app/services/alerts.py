"""알림 규칙 평가 및 외부 채널 전송(Slack/Telegram). 핵심 키워드 감지 시 관련 부서·임원 실시간 전송."""
import logging
from collections.abc import Iterable

import httpx

from app.config import get_settings
from app.models import AlertRule, Document

log = logging.getLogger(__name__)
SEVERITY_ICON = {"LOW": "🔵", "MEDIUM": "🟡", "HIGH": "🟠", "CRITICAL": "🔴"}


def evaluate_rules(doc: Document, rules: Iterable[AlertRule]) -> list[tuple[AlertRule, str]]:
    text = " ".join([doc.title or "", doc.summary or "", " ".join(map(str, (doc.fields or {}).values()))])
    hits: list[tuple[AlertRule, str]] = []
    for r in rules:
        if r.use_case and r.use_case != doc.use_case:
            continue
        if doc.impact_score < (r.min_impact or 0):
            continue
        if r.negative_only and doc.sentiment != "NEGATIVE":
            continue
        matched = [k for k in (r.keywords or []) if k and k in text]
        if r.keywords and not matched:
            continue
        hits.append((r, f"[{r.name}] {doc.title[:80]} (영향도 {doc.impact_score}, {doc.sentiment}"
                        + (f", 키워드: {', '.join(matched)}" if matched else "") + ")"))
    return hits


async def notify_external(payload: dict) -> list[str]:
    """설정된 채널로 전송. 실패해도 예외를 올리지 않고 전송된 채널 목록을 반환."""
    s = get_settings()
    text = f"{SEVERITY_ICON.get(payload.get('severity', ''), '')} 대외협력 인텔리전스 알림\n{payload.get('message')}"
    sent: list[str] = []
    async with httpx.AsyncClient(timeout=10) as c:
        if s.slack_webhook_url:
            try:
                (await c.post(s.slack_webhook_url, json={"text": text})).raise_for_status()
                sent.append("slack")
            except httpx.HTTPError as e:
                log.error("slack notify failed: %s", type(e).__name__)  # 웹훅 URL 자체가 비밀이므로 미기록
        if s.telegram_bot_token and s.telegram_chat_id:
            try:
                url = f"https://api.telegram.org/bot{s.telegram_bot_token}/sendMessage"
                (await c.post(url, json={"chat_id": s.telegram_chat_id, "text": text})).raise_for_status()
                sent.append("telegram")
            except httpx.HTTPError as e:
                # 예외 메시지·트레이스에 봇 토큰이 포함된 URL이 들어가므로 유형만 기록
                log.error("telegram notify failed: %s", type(e).__name__)
    return sent
