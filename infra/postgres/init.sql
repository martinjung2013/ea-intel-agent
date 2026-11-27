-- PostgreSQL 초기화: 확장 + 기준 DDL (애플리케이션 ORM 모델과 동일 구조)
-- 운영 스키마 변경은 Alembic 마이그레이션으로 관리 (docs/04_개발/01_개발_표준_가이드.md)
CREATE EXTENSION IF NOT EXISTS pg_trgm;   -- 제목/요약 부분일치 검색 가속

CREATE TABLE IF NOT EXISTS sources (
  id VARCHAR(32) PRIMARY KEY,
  name VARCHAR(200) NOT NULL,
  use_case VARCHAR(20) NOT NULL,
  spec JSON NOT NULL,
  schedule_cron VARCHAR(100),
  enabled BOOLEAN NOT NULL DEFAULT TRUE,
  last_run_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE sources ADD COLUMN IF NOT EXISTS topic VARCHAR(30) NOT NULL DEFAULT 'GENERAL';
CREATE INDEX IF NOT EXISTS ix_sources_use_case ON sources(use_case);
CREATE INDEX IF NOT EXISTS ix_sources_topic ON sources(topic);

CREATE TABLE IF NOT EXISTS crawl_jobs (
  id VARCHAR(32) PRIMARY KEY,
  source_id VARCHAR(32) REFERENCES sources(id),
  use_case VARCHAR(20),
  nl_request TEXT,
  spec JSON NOT NULL,
  plan JSON,
  status VARCHAR(30) NOT NULL DEFAULT 'PLANNING',
  progress INTEGER NOT NULL DEFAULT 0,
  item_count INTEGER NOT NULL DEFAULT 0,
  new_count INTEGER NOT NULL DEFAULT 0,
  alert_count INTEGER NOT NULL DEFAULT 0,
  export_path VARCHAR(500),
  error TEXT,
  requested_by VARCHAR(100) NOT NULL DEFAULT 'ui',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  started_at TIMESTAMPTZ,
  finished_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_crawl_jobs_status ON crawl_jobs(status);
CREATE INDEX IF NOT EXISTS ix_crawl_jobs_source_id ON crawl_jobs(source_id);

CREATE TABLE IF NOT EXISTS documents (
  id VARCHAR(32) PRIMARY KEY,
  job_id VARCHAR(32) REFERENCES crawl_jobs(id),
  source_id VARCHAR(32),
  use_case VARCHAR(20) NOT NULL DEFAULT 'MEDIA',
  title TEXT NOT NULL,
  url TEXT,
  url_hash VARCHAR(64) NOT NULL,
  fields JSON NOT NULL DEFAULT '{}',
  summary TEXT,
  sentiment VARCHAR(10) NOT NULL DEFAULT 'NEUTRAL',
  sentiment_score DOUBLE PRECISION NOT NULL DEFAULT 0,
  impact_score INTEGER NOT NULL DEFAULT 0,
  impact_direction VARCHAR(10) NOT NULL DEFAULT 'NEUTRAL',
  keywords JSON NOT NULL DEFAULT '[]',
  stakeholders JSON NOT NULL DEFAULT '[]',
  collected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_documents_url_hash UNIQUE (url_hash)
);
ALTER TABLE documents ADD COLUMN IF NOT EXISTS topic VARCHAR(30) NOT NULL DEFAULT 'GENERAL';
CREATE INDEX IF NOT EXISTS ix_documents_use_case ON documents(use_case);
CREATE INDEX IF NOT EXISTS ix_documents_topic ON documents(topic);
CREATE INDEX IF NOT EXISTS ix_documents_job_id ON documents(job_id);
CREATE INDEX IF NOT EXISTS ix_documents_source_id ON documents(source_id);
CREATE INDEX IF NOT EXISTS ix_documents_collected_at ON documents(collected_at DESC);
CREATE INDEX IF NOT EXISTS ix_documents_title_trgm ON documents USING gin (title gin_trgm_ops);

CREATE TABLE IF NOT EXISTS alert_rules (
  id VARCHAR(32) PRIMARY KEY,
  name VARCHAR(200) NOT NULL,
  keywords JSON NOT NULL DEFAULT '[]',
  use_case VARCHAR(20),
  min_impact INTEGER NOT NULL DEFAULT 0,
  negative_only BOOLEAN NOT NULL DEFAULT FALSE,
  severity VARCHAR(10) NOT NULL DEFAULT 'MEDIUM',
  channels JSON NOT NULL DEFAULT '["ui"]',
  recipients JSON NOT NULL DEFAULT '[]',
  enabled BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS alerts (
  id VARCHAR(32) PRIMARY KEY,
  rule_id VARCHAR(32) REFERENCES alert_rules(id) ON DELETE SET NULL,
  document_id VARCHAR(32) NOT NULL REFERENCES documents(id),
  severity VARCHAR(10) NOT NULL DEFAULT 'MEDIUM',
  message TEXT NOT NULL,
  status VARCHAR(10) NOT NULL DEFAULT 'OPEN',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_alerts_status ON alerts(status);
CREATE INDEX IF NOT EXISTS ix_alerts_document_id ON alerts(document_id);
CREATE INDEX IF NOT EXISTS ix_alerts_created_at ON alerts(created_at DESC);

CREATE TABLE IF NOT EXISTS stakeholders (
  id VARCHAR(32) PRIMARY KEY,
  name VARCHAR(100) NOT NULL UNIQUE,
  category VARCHAR(30) NOT NULL,
  organization VARCHAR(200),
  stance VARCHAR(10) NOT NULL DEFAULT 'NEUTRAL',
  influence INTEGER NOT NULL DEFAULT 50,
  interests JSON NOT NULL DEFAULT '[]',
  mention_count INTEGER NOT NULL DEFAULT 0,
  last_mentioned_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS users (
  id VARCHAR(32) PRIMARY KEY,
  username VARCHAR(64) NOT NULL UNIQUE,
  display_name VARCHAR(100) NOT NULL,
  password_hash VARCHAR(200) NOT NULL,         -- pbkdf2_sha256$iter$salt$hash
  role VARCHAR(20) NOT NULL DEFAULT 'analyst', -- admin | analyst | viewer
  active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_login_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS audit_logs (
  id SERIAL PRIMARY KEY,
  actor VARCHAR(100) NOT NULL,
  action VARCHAR(100) NOT NULL,
  target VARCHAR(100),
  detail JSON NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
