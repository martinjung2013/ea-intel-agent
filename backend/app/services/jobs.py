"""작업 오케스트레이션: 계획 수립 → 승인 → (Kafka) → 실행."""
from datetime import UTC, datetime

from app.agent.execution_graph import execution_graph
from app.agent.planning_graph import planning_graph
from app.crawler.spec import CrawlSpec
from app.db import SessionLocal
from app.infra.bus import TOPIC_CRAWL_REQUESTED, get_bus
from app.models import AuditLog, CrawlJob, Source


class JobStateError(Exception):
    pass


async def create_plan(request: str | None, spec: dict | None, source_id: str | None = None,
                      requested_by: str = "ui") -> CrawlJob:
    result = await planning_graph.ainvoke({"request": request or "", "spec": spec or {}})
    plan = result.get("plan") or {}
    final_spec = result.get("spec") or spec or {}
    status = "PLAN_FAILED" if plan.get("error") else "AWAITING_APPROVAL"
    async with SessionLocal() as db:
        job = CrawlJob(source_id=source_id, nl_request=request, spec=final_spec, plan=plan, status=status,
                       use_case=final_spec.get("use_case"), requested_by=requested_by, error=plan.get("error"))
        db.add(job)
        await db.flush()  # INSERT로 PK(default=_uuid)를 확정해야 감사 로그에 대상 ID가 남는다
        db.add(AuditLog(actor=requested_by, action="job.plan", target=job.id, detail={"status": status}))
        await db.commit()
        await db.refresh(job)
        return job


async def approve_job(job_id: str, spec_override: dict | None = None, actor: str = "ui") -> CrawlJob:
    async with SessionLocal() as db:
        job = await db.get(CrawlJob, job_id)
        if job is None:
            raise JobStateError("작업을 찾을 수 없습니다")
        if job.status not in ("AWAITING_APPROVAL", "FAILED", "SUCCEEDED"):
            raise JobStateError(f"현재 상태({job.status})에서는 승인/재실행할 수 없습니다")
        spec = CrawlSpec.model_validate(spec_override or job.spec)  # 실행 직전 최종 검증
        job.spec = spec.model_dump(mode="json")
        job.use_case = spec.use_case
        job.status, job.progress, job.error = "QUEUED", 0, None
        db.add(AuditLog(actor=actor, action="job.approve", target=job.id, detail={}))
        await db.commit()
        await db.refresh(job)
    await get_bus().publish(TOPIC_CRAWL_REQUESTED, {"job_id": job.id}, key=job.id)
    return job


async def cancel_job(job_id: str, actor: str = "ui") -> CrawlJob:
    async with SessionLocal() as db:
        job = await db.get(CrawlJob, job_id)
        if job is None:
            raise JobStateError("작업을 찾을 수 없습니다")
        if job.status in ("RUNNING",):
            raise JobStateError("실행 중인 작업은 취소할 수 없습니다")
        job.status = "CANCELLED"
        db.add(AuditLog(actor=actor, action="job.cancel", target=job.id, detail={}))
        await db.commit()
        return job


async def run_job(job_id: str) -> None:
    """워커(Kafka 소비자) 또는 인메모리 버스 핸들러에서 호출."""
    async with SessionLocal() as db:
        job = await db.get(CrawlJob, job_id)
        if job is None or job.status != "QUEUED":
            return  # 멱등성: 중복 메시지 무시
        spec, source_id = job.spec, job.source_id
        if source_id:
            src = await db.get(Source, source_id)
            if src:
                src.last_run_at = datetime.now(UTC)
                await db.commit()
    await execution_graph.ainvoke({"job_id": job_id, "spec": spec, "source_id": source_id})


async def handle_crawl_requested(payload: dict) -> None:
    await run_job(payload["job_id"])


async def run_source_now(source_id: str, actor: str = "scheduler") -> CrawlJob:
    """등록된 소스는 이미 검증된 명세이므로 계획 단계 없이 바로 실행(사전 승인된 정기 수집)."""
    async with SessionLocal() as db:
        src = await db.get(Source, source_id)
        if src is None:
            raise JobStateError("소스를 찾을 수 없습니다")
        job = CrawlJob(source_id=src.id, spec=src.spec, use_case=src.use_case, status="AWAITING_APPROVAL",
                       requested_by=actor, plan={"steps": [f"정기 수집: {src.name}"], "preview": []})
        src.last_run_at = datetime.now(UTC)
        db.add(job)
        await db.commit()
        await db.refresh(job)
    return await approve_job(job.id, actor=actor)
