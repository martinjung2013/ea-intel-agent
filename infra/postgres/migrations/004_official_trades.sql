-- 004: 공식 수치 원천(국토교통부 아파트 매매 실거래가). 멱등. API 기동 시 create_all이 동일 테이블을 생성한다.
CREATE TABLE IF NOT EXISTS official_trades (
  id SERIAL PRIMARY KEY,
  source VARCHAR(30) NOT NULL DEFAULT 'molit_apt_trade',
  lawd_cd VARCHAR(5) NOT NULL,          -- 법정동코드 앞 5자리(시군구)
  umd_nm VARCHAR(40) NOT NULL,          -- 법정동
  apt_nm VARCHAR(100) NOT NULL,         -- 아파트명
  apt_seq VARCHAR(40),                  -- 단지 일련번호
  area_m2 DOUBLE PRECISION NOT NULL,    -- 전용면적
  floor INTEGER,
  price_won BIGINT NOT NULL,            -- 거래금액(원) = dealAmount(만원) × 10,000
  deal_date DATE NOT NULL,              -- 계약일
  build_year INTEGER,
  cancelled BOOLEAN NOT NULL DEFAULT FALSE,  -- cdealType='O'(해제) → 통계 제외
  dealing_gbn VARCHAR(20),
  fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_official_trade UNIQUE (lawd_cd, apt_nm, umd_nm, area_m2, floor, deal_date, price_won)
);
CREATE INDEX IF NOT EXISTS ix_official_trades_lawd_cd ON official_trades(lawd_cd);
CREATE INDEX IF NOT EXISTS ix_official_trades_deal_date ON official_trades(deal_date);
CREATE INDEX IF NOT EXISTS ix_official_trades_umd_nm ON official_trades(umd_nm);
CREATE INDEX IF NOT EXISTS ix_official_trades_apt_nm ON official_trades(apt_nm);
