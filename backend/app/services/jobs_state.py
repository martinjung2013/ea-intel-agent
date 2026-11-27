"""작업 상태 갱신 (DB 영속 + Redis 캐시로 UI 폴링 부하 완화)."""
import json
from typing import Any

from app.db import SessionLocal
from app.infra.cache import get_cache
from app.models import CrawlJob


async def update_job(job_id: str, **fields: Any) -> None:
    async with SessionLocal() as db:
        job = await db.get(CrawlJob, job_id)
        if job is None:
            return
        for k, v in fields.items():
            setattr(job, k, v)
        await db.commit()
        snap = {"id": job.id, "status": job.status, "progress": job.progress, "item_count": job.item_count,
                "new_count": job.new_count, "alert_count": job.alert_count, "error": job.error}
    await get_cache().set(f"job:{job_id}:status", json.dumps(snap, ensure_ascii=False), ttl=3600)
