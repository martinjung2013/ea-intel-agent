"""이벤트 버스. KAFKA_BOOTSTRAP이 있으면 Kafka, 없으면 인프로세스 디스패치.

토픽 설계 (docs/03_설계/05_이벤트_설계서.md 참조)
  ea.crawl.requested   승인된 수집 작업 → 워커가 소비하여 실행
  ea.crawl.completed   수집 완료 통계
  ea.document.analyzed 분석 완료 문서 (다운스트림 BI/검색 연동용)
  ea.alert.created     알림 생성 → 노티파이어가 Slack/Telegram/Hermes로 전파
  ea.crawl.dlq         처리 실패 메시지
"""
import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.config import get_settings

log = logging.getLogger(__name__)

TOPIC_CRAWL_REQUESTED = "ea.crawl.requested"
TOPIC_CRAWL_COMPLETED = "ea.crawl.completed"
TOPIC_DOC_ANALYZED = "ea.document.analyzed"
TOPIC_ALERT_CREATED = "ea.alert.created"
TOPIC_DLQ = "ea.crawl.dlq"
TOPIC_RAG_INDEXED = "ea.rag.indexed"            # 실시간 색인 완료(문서 ID 목록·격리 건수)
TOPIC_IMPROVE_REQUESTED = "ea.rag.improve.requested"  # 재귀 개선 실행 요청 → 워커
TOPIC_OFFICIAL_SYNC = "ea.official.sync.requested"   # 공식 실거래가 동기화 요청 → 워커
ALL_TOPICS = [TOPIC_CRAWL_REQUESTED, TOPIC_CRAWL_COMPLETED, TOPIC_DOC_ANALYZED, TOPIC_ALERT_CREATED, TOPIC_DLQ,
              TOPIC_RAG_INDEXED, TOPIC_IMPROVE_REQUESTED, TOPIC_OFFICIAL_SYNC]

Handler = Callable[[dict[str, Any]], Awaitable[None]]


class EventBus:
    """인메모리 구현(로컬 단독 실행/테스트). 구독 핸들러를 즉시 호출한다."""

    kafka = False

    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = {}
        self._tasks: set[asyncio.Task] = set()
        self.published: list[tuple[str, dict]] = []

    def subscribe(self, topic: str, handler: Handler) -> None:
        self._handlers.setdefault(topic, []).append(handler)

    async def start(self) -> None: ...

    async def stop(self) -> None:
        await self.drain()

    async def _safe(self, topic: str, h: Handler, payload: dict) -> None:
        try:
            await h(payload)
        except Exception:  # 핸들러 실패가 발행자를 막지 않도록
            log.exception("in-memory handler failed: %s", topic)

    async def publish(self, topic: str, payload: dict[str, Any], key: str | None = None) -> None:
        """핸들러를 백그라운드 태스크로 실행(API 응답을 막지 않음)."""
        self.published.append((topic, payload))
        for h in self._handlers.get(topic, []):
            t = asyncio.create_task(self._safe(topic, h, payload))
            self._tasks.add(t)
            t.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        """테스트/종료 시 진행 중 핸들러 완료 대기."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)


def kafka_client_kwargs(s) -> dict[str, Any]:
    """Kafka 생산자·소비자 공통 연결 인자. 로컬은 PLAINTEXT, Azure Event Hubs는 SASL_SSL+PLAIN(DEC-43)."""
    kw: dict[str, Any] = {"bootstrap_servers": s.kafka_bootstrap}
    if s.kafka_security_protocol.upper() != "PLAINTEXT":
        from aiokafka.helpers import create_ssl_context

        kw.update(security_protocol=s.kafka_security_protocol.upper(), sasl_mechanism=s.kafka_sasl_mechanism or "PLAIN",
                  sasl_plain_username=s.kafka_sasl_username, sasl_plain_password=s.kafka_sasl_password,
                  ssl_context=create_ssl_context())
    return kw


class KafkaBus(EventBus):
    kafka = True

    def __init__(self, bootstrap: str) -> None:
        super().__init__()
        self._bootstrap = bootstrap
        self._producer = None

    async def start(self) -> None:
        from aiokafka import AIOKafkaProducer

        self._producer = AIOKafkaProducer(
            **{**kafka_client_kwargs(get_settings()), "bootstrap_servers": self._bootstrap},
            value_serializer=lambda v: json.dumps(v, ensure_ascii=False, default=str).encode("utf-8"),
            key_serializer=lambda k: k.encode("utf-8") if k else None,
            acks="all",
            enable_idempotence=True,
        )
        await self._producer.start()

    async def stop(self) -> None:
        if self._producer:
            await self._producer.stop()

    async def publish(self, topic: str, payload: dict[str, Any], key: str | None = None) -> None:
        self.published.append((topic, payload))
        if self._producer is None:
            await self.start()
        await self._producer.send_and_wait(topic, payload, key=key)


_bus: EventBus | None = None


def get_bus() -> EventBus:
    global _bus
    if _bus is None:
        b = get_settings().kafka_bootstrap
        _bus = KafkaBus(b) if b else EventBus()
    return _bus
