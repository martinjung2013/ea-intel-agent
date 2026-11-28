"""워커 프로세스: Kafka 소비자 + cron 스케줄러 + 알림 노티파이어.

실행: python -m app.worker
- ea.crawl.requested 소비 → 실행 그래프 수행 (실패 시 ea.crawl.dlq로 이동)
- ea.alert.created 소비 → Slack/Telegram 전송
- 매 30초 등록 소스의 cron 도래 여부 확인 → 정기 수집 작업 발행
"""
import asyncio
import json
import logging
import signal
from datetime import UTC, datetime

from croniter import croniter
from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal, init_db
from app.infra.bus import (
    TOPIC_ALERT_CREATED,
    TOPIC_CRAWL_REQUESTED,
    TOPIC_DLQ,
    TOPIC_IMPROVE_REQUESTED,
    TOPIC_OFFICIAL_SYNC,
    get_bus,
    kafka_client_kwargs,
)
from app.infra.cache import get_cache
from app.models import Source
from app.official.service import handle_sync_requested
from app.rag.improve_graph import handle_improve_requested
from app.seed import seed
from app.services.alerts import notify_external
from app.services.jobs import handle_crawl_requested, run_source_now

log = logging.getLogger("worker")
HANDLERS = {TOPIC_CRAWL_REQUESTED: handle_crawl_requested, TOPIC_ALERT_CREATED: notify_external,
            TOPIC_IMPROVE_REQUESTED: handle_improve_requested, TOPIC_OFFICIAL_SYNC: handle_sync_requested}


async def consume(stop: asyncio.Event) -> None:
    from aiokafka import AIOKafkaConsumer

    s = get_settings()
    consumer = AIOKafkaConsumer(
        *HANDLERS, **kafka_client_kwargs(s), group_id=s.kafka_group_id, enable_auto_commit=False,
        auto_offset_reset="earliest", value_deserializer=lambda b: json.loads(b.decode("utf-8")),
        max_poll_interval_ms=1_800_000,  # 장시간 크롤링 고려
    )
    await consumer.start()
    bus = get_bus()
    try:
        while not stop.is_set():
            batch = await consumer.getmany(timeout_ms=1000, max_records=5)
            for _tp, msgs in batch.items():
                for m in msgs:
                    try:
                        await HANDLERS[m.topic](m.value)
                    except Exception as e:
                        log.exception("handler failed topic=%s", m.topic)
                        await bus.publish(TOPIC_DLQ, {"topic": m.topic, "payload": m.value, "error": str(e)})
            if batch:
                await consumer.commit()  # 처리 후 커밋(at-least-once) + run_job 멱등성
    finally:
        await consumer.stop()


async def scheduler(stop: asyncio.Event) -> None:
    s = get_settings()
    while not stop.is_set():
        try:
            now = datetime.now(UTC)
            async with SessionLocal() as db:
                sources = (await db.scalars(select(Source).where(Source.enabled.is_(True),
                                                                 Source.schedule_cron.is_not(None)))).all()
            for src in sources:
                base = src.last_run_at or src.created_at
                if base.tzinfo is None:
                    base = base.replace(tzinfo=UTC)
                due = croniter(src.schedule_cron, base).get_next(datetime)
                # 다중 워커 중복 실행 방지: Redis SADD를 분산 락으로 사용
                if due <= now and await get_cache().sadd_new("sched:fired", f"{src.id}:{due.isoformat()}"):
                    log.info("scheduled run: %s", src.name)
                    await run_source_now(src.id)
            if s.data_go_kr_service_key and await get_cache().sadd_new("official:synced", now.date().isoformat()):
                log.info("daily official sync enqueued")
                await get_bus().publish(TOPIC_OFFICIAL_SYNC, {"districts": None, "months": None}, key="molit")
        except Exception:
            log.exception("scheduler tick failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=30)
        except TimeoutError:
            pass


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    s = get_settings()
    await init_db()
    await seed()
    bus = get_bus()
    await bus.start()
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            asyncio.get_running_loop().add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows
            pass
    tasks = []
    if bus.kafka:
        tasks.append(asyncio.create_task(consume(stop)))
    else:
        bus.subscribe(TOPIC_CRAWL_REQUESTED, handle_crawl_requested)
        bus.subscribe(TOPIC_ALERT_CREATED, notify_external)
        bus.subscribe(TOPIC_IMPROVE_REQUESTED, handle_improve_requested)
        bus.subscribe(TOPIC_OFFICIAL_SYNC, handle_sync_requested)
    if s.scheduler_enabled:
        tasks.append(asyncio.create_task(scheduler(stop)))
    await stop.wait() if not tasks else await asyncio.gather(*tasks)
    await bus.stop()


if __name__ == "__main__":
    asyncio.run(main())
