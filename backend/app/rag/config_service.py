"""버전 관리되는 RAG 설정. 운영(ACTIVE)은 1개, 개선 루프 산출물은 CANDIDATE로 저장 후 관리자 승인 시 승격."""
from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import RagConfig

DEFAULT_PARAMS = {
    "alpha": 0.5,            # 밀집(벡터) 가중. 1-α는 희소(BM25)
    "rrf_k": 60,             # RRF 상수
    "candidate_k": 30,       # 각 검색기 후보 수
    "top_k": 5,              # 최종 문서 수
    "freshness_weight": 0.1, # 최신성 가중
    "half_life_days": 30,    # 최신성 반감기
    "quality_weight": 0.1,   # 품질 점수 가중
    "query_expansion": True, # 동의어 확장
    "min_relevance": 0.5,    # 질문 핵심어 근거 포함률 하한(미만이면 답변 보류)
    "use_official": True,    # 가격 질문은 공식 실거래 통계를 1순위 근거로 사용
    "chunk_size": 300,       # 색인 청크 길이(변경 시 재색인 필요)
    "chunk_overlap": 50,
}
# 개선 루프가 자동 탐색하는 범위(재색인이 필요 없는 검색 파라미터만)
SEARCH_SPACE = {
    "alpha": (0.0, 1.0, 0.2),
    "rrf_k": (10, 120, 30),
    "candidate_k": (10, 60, 10),
    "freshness_weight": (0.0, 0.5, 0.1),
    "quality_weight": (0.0, 0.5, 0.1),
    "min_relevance": (0.3, 0.8, 0.1),
}


async def get_active() -> RagConfig:
    async with SessionLocal() as db:
        cfg = await db.scalar(select(RagConfig).where(RagConfig.status == "ACTIVE").order_by(RagConfig.version.desc()))
        if cfg is None:
            cfg = RagConfig(version=1, params=DEFAULT_PARAMS, status="ACTIVE", created_by="system")
            db.add(cfg)
            await db.commit()
            await db.refresh(cfg)
        return cfg


async def save_candidate(params: dict, metrics: dict, created_by: str) -> RagConfig:
    async with SessionLocal() as db:
        v = (await db.scalar(select(func.max(RagConfig.version)))) or 0
        cfg = RagConfig(version=v + 1, params=params, metrics=metrics, status="CANDIDATE", created_by=created_by)
        db.add(cfg)
        await db.commit()
        await db.refresh(cfg)
        return cfg


async def promote(config_id: str) -> RagConfig:
    async with SessionLocal() as db:
        cfg = await db.get(RagConfig, config_id)
        if cfg is None:
            raise ValueError("설정을 찾을 수 없습니다")
        for old in (await db.scalars(select(RagConfig).where(RagConfig.status == "ACTIVE"))).all():
            old.status = "RETIRED"
        cfg.status = "ACTIVE"
        await db.commit()
        await db.refresh(cfg)
        return cfg
