"""비동기 SQLAlchemy 엔진/세션. 운영은 PostgreSQL(asyncpg)+pgvector, 로컬·테스트는 SQLite(aiosqlite)."""
import logging
from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings

log = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


_settings = get_settings()
engine = create_async_engine(_settings.database_url, pool_pre_ping=True, future=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)

# pgvector 사용 가능 여부(기동 시 확인). False면 RAG 검색은 애플리케이션 메모리 연산으로 폴백
PGVECTOR = {"enabled": False}


async def init_db() -> None:
    from app import models  # noqa: F401  (메타데이터 등록)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if conn.dialect.name == "postgresql":
            # 기존 배포 DB용 멱등 변경(Alembic 도입 전 임시). 동일 내용: infra/postgres/migrations/002, 003
            for stmt in _PG_MIGRATIONS:
                await conn.exec_driver_sql(stmt)
    if engine.dialect.name == "postgresql":
        await _init_pgvector()


async def _init_pgvector() -> None:
    dim = _settings.embed_dim
    try:
        async with engine.begin() as conn:
            await conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector")
            await conn.exec_driver_sql(f"ALTER TABLE rag_chunks ADD COLUMN IF NOT EXISTS embedding_vec vector({dim})")
            await conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_rag_chunks_hnsw ON rag_chunks "
                                       "USING hnsw (embedding_vec vector_cosine_ops)")
            await conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_rag_chunks_trgm ON rag_chunks "
                                       "USING gin (text gin_trgm_ops)")
        PGVECTOR["enabled"] = True
    except Exception as e:  # 확장 미설치 등 → 폴백
        log.warning("pgvector 사용 불가, 메모리 검색으로 폴백: %s", type(e).__name__)
        PGVECTOR["enabled"] = False


_PG_MIGRATIONS = [
    "CREATE EXTENSION IF NOT EXISTS pg_trgm",
    "ALTER TABLE sources ADD COLUMN IF NOT EXISTS topic VARCHAR(30) NOT NULL DEFAULT 'GENERAL'",
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS topic VARCHAR(30) NOT NULL DEFAULT 'GENERAL'",
    "CREATE INDEX IF NOT EXISTS ix_sources_topic ON sources(topic)",
    "CREATE INDEX IF NOT EXISTS ix_documents_topic ON documents(topic)",
    # 003: 데이터 품질·사실
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS quality_score DOUBLE PRECISION NOT NULL DEFAULT 0",
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS quality_flags JSON NOT NULL DEFAULT '[]'",
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS dq_status VARCHAR(12) NOT NULL DEFAULT 'PENDING'",
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS facts JSON NOT NULL DEFAULT '{}'",
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS simhash VARCHAR(16)",
    "ALTER TABLE documents ADD COLUMN IF NOT EXISTS indexed_at TIMESTAMPTZ",
    "CREATE INDEX IF NOT EXISTS ix_documents_dq_status ON documents(dq_status)",
]


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session
