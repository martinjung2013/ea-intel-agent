-- 003: 실시간 하이브리드 RAG + 데이터 품질 + 평가·재귀 개선. 멱등.
-- API 기동 시 app/db.py(_PG_MIGRATIONS, _init_pgvector)가 동일 작업을 자동 수행한다.
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS vector;

ALTER TABLE documents ADD COLUMN IF NOT EXISTS quality_score DOUBLE PRECISION NOT NULL DEFAULT 0;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS quality_flags JSON NOT NULL DEFAULT '[]';
ALTER TABLE documents ADD COLUMN IF NOT EXISTS dq_status VARCHAR(12) NOT NULL DEFAULT 'PENDING';
ALTER TABLE documents ADD COLUMN IF NOT EXISTS facts JSON NOT NULL DEFAULT '{}';
ALTER TABLE documents ADD COLUMN IF NOT EXISTS simhash VARCHAR(16);
ALTER TABLE documents ADD COLUMN IF NOT EXISTS indexed_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS ix_documents_dq_status ON documents(dq_status);

CREATE TABLE IF NOT EXISTS rag_chunks (
  id VARCHAR(32) PRIMARY KEY,
  document_id VARCHAR(32) NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL DEFAULT 0,
  text TEXT NOT NULL,
  embedding JSON NOT NULL DEFAULT '[]',          -- 이식용 원본
  embedding_vec vector(512),                     -- pgvector (EMBED_DIM과 일치)
  embed_model VARCHAR(50) NOT NULL DEFAULT 'hashing',
  topic VARCHAR(30) NOT NULL DEFAULT 'GENERAL',
  regions JSON NOT NULL DEFAULT '[]',
  quality_score DOUBLE PRECISION NOT NULL DEFAULT 0,
  collected_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_rag_chunks_document_id ON rag_chunks(document_id);
CREATE INDEX IF NOT EXISTS ix_rag_chunks_topic ON rag_chunks(topic);
CREATE INDEX IF NOT EXISTS ix_rag_chunks_hnsw ON rag_chunks USING hnsw (embedding_vec vector_cosine_ops);
CREATE INDEX IF NOT EXISTS ix_rag_chunks_trgm ON rag_chunks USING gin (text gin_trgm_ops);

CREATE TABLE IF NOT EXISTS eval_items (
  id VARCHAR(32) PRIMARY KEY, question TEXT NOT NULL, expected_answer TEXT NOT NULL,
  expected_doc_id VARCHAR(32), kind VARCHAR(20) NOT NULL DEFAULT 'lookup',
  origin VARCHAR(20) NOT NULL DEFAULT 'synthetic', active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS rag_configs (
  id VARCHAR(32) PRIMARY KEY, version INTEGER NOT NULL, params JSON NOT NULL, metrics JSON NOT NULL DEFAULT '{}',
  status VARCHAR(12) NOT NULL DEFAULT 'CANDIDATE', created_by VARCHAR(100) NOT NULL DEFAULT 'system',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS improvement_runs (
  id VARCHAR(32) PRIMARY KEY, status VARCHAR(12) NOT NULL DEFAULT 'RUNNING', base_config_id VARCHAR(32),
  best_config_id VARCHAR(32), iterations JSON NOT NULL DEFAULT '[]', recommendations JSON NOT NULL DEFAULT '[]',
  baseline JSON NOT NULL DEFAULT '{}', best JSON NOT NULL DEFAULT '{}', error TEXT,
  requested_by VARCHAR(100) NOT NULL DEFAULT 'system', created_at TIMESTAMPTZ NOT NULL DEFAULT now(), finished_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS rag_queries (
  id VARCHAR(32) PRIMARY KEY, question TEXT NOT NULL, answer TEXT NOT NULL, citations JSON NOT NULL DEFAULT '[]',
  grounded BOOLEAN NOT NULL DEFAULT FALSE, unsupported JSON NOT NULL DEFAULT '[]', confidence DOUBLE PRECISION NOT NULL DEFAULT 0,
  config_version INTEGER, asked_by VARCHAR(100) NOT NULL DEFAULT 'anonymous', feedback INTEGER, correction TEXT,
  latency_ms INTEGER NOT NULL DEFAULT 0, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_rag_queries_created_at ON rag_queries(created_at DESC);
