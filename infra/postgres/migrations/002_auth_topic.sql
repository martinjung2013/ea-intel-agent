-- 002: 본인 확인(사용자) + 주제(부동산) 확장. 멱등 — 기존 배포 DB에 그대로 실행 가능
-- 실행: docker compose exec -T postgres psql -U ea -d ea_intel -f - < infra/postgres/migrations/002_auth_topic.sql
-- (API 기동 시에도 app/db.py의 _PG_MIGRATIONS가 컬럼 추가를 자동 수행)
BEGIN;
CREATE TABLE IF NOT EXISTS users (
  id VARCHAR(32) PRIMARY KEY,
  username VARCHAR(64) NOT NULL UNIQUE,
  display_name VARCHAR(100) NOT NULL,
  password_hash VARCHAR(200) NOT NULL,
  role VARCHAR(20) NOT NULL DEFAULT 'analyst',
  active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_login_at TIMESTAMPTZ
);
ALTER TABLE sources ADD COLUMN IF NOT EXISTS topic VARCHAR(30) NOT NULL DEFAULT 'GENERAL';
ALTER TABLE documents ADD COLUMN IF NOT EXISTS topic VARCHAR(30) NOT NULL DEFAULT 'GENERAL';
CREATE INDEX IF NOT EXISTS ix_sources_topic ON sources(topic);
CREATE INDEX IF NOT EXISTS ix_documents_topic ON documents(topic);
COMMIT;
