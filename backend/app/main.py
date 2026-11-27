"""FastAPI 진입점.

- KAFKA 미설정(로컬 단독 모드): 승인 이벤트를 인메모리 버스가 받아 API 프로세스에서 바로 실행
- KAFKA 설정(운영 모드): API는 이벤트만 발행, 실행은 app.worker가 담당
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.rag_routes import rag_router
from app.api.routes import health_router, public_router, router
from app.config import get_settings
from app.db import init_db
from app.infra.bus import (
    TOPIC_ALERT_CREATED,
    TOPIC_CRAWL_REQUESTED,
    TOPIC_IMPROVE_REQUESTED,
    TOPIC_OFFICIAL_SYNC,
    get_bus,
)
from app.official.service import handle_sync_requested
from app.rag.improve_graph import handle_improve_requested
from app.seed import seed
from app.services.alerts import notify_external
from app.services.jobs import handle_crawl_requested

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    await seed()
    bus = get_bus()
    if not bus.kafka:
        bus.subscribe(TOPIC_CRAWL_REQUESTED, handle_crawl_requested)
        bus.subscribe(TOPIC_ALERT_CREATED, notify_external)
        bus.subscribe(TOPIC_IMPROVE_REQUESTED, handle_improve_requested)
        bus.subscribe(TOPIC_OFFICIAL_SYNC, handle_sync_requested)
    await bus.start()
    yield
    await bus.stop()


settings = get_settings()
_docs = settings.env != "prod"  # 운영에서는 /docs·/openapi.json 비공개
app = FastAPI(title=settings.app_name, version="1.1.0", lifespan=lifespan,
              docs_url="/docs" if _docs else None, redoc_url=None, openapi_url="/openapi.json" if _docs else None)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
                   allow_credentials=True, allow_methods=["GET", "POST", "PUT", "DELETE"],
                   allow_headers=["Content-Type", "X-API-Key", "X-Background-Poll"])
app.include_router(health_router)
app.include_router(public_router)
app.include_router(router)
app.include_router(rag_router)
