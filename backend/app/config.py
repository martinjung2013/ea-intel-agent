"""애플리케이션 설정. 모든 값은 환경변수(.env)로 주입하며 코드에 비밀값을 두지 않는다."""
from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "EA Intelligence Crawling Agent"
    env: str = "local"  # local | dev | prod
    api_key: str = ""  # 기계 클라이언트(MCP/Hermes)용. 비어 있으면 API 키 인증 경로 없음
    api_key_readonly: str = ""  # 챗봇 경로(MCP) 전용 읽기 키(G-I4): 조회·질의만, 운영자 API는 403. api_key와 달라야 한다
    cors_origins: str = "http://localhost:5173,http://localhost:8080"

    # 사용자 인증·세션 (본인 확인)
    auth_required: bool = True              # false는 로컬 개발 전용
    session_idle_ttl_sec: int = 1200        # 20분 동안 사용자 활동이 없으면 세션 종료(슬라이딩 TTL)
    session_max_age_sec: int = 28800        # 활동이 있어도 8시간이 지나면 재로그인
    session_cookie_secure: bool = False     # HTTPS 운영에서는 true
    login_max_failures: int = 5             # 연속 실패 허용 횟수
    login_lockout_sec: int = 900            # 잠금 시간(15분)
    admin_username: str = ""                # 최초 기동 시 사용자가 없으면 이 계정으로 관리자 생성
    admin_password: str = ""
    rule_mode_requires_user: bool = True    # LLM 키 없는(규칙 엔진) 모드: 로그인 본인 확인 사용자만 수집 실행

    # 저장소 / 인프라 (미설정 시 인메모리·SQLite 폴백으로 단독 실행 가능)
    database_url: str = "sqlite+aiosqlite:///./ea_intel.db"
    redis_url: str = ""
    kafka_bootstrap: str = ""
    kafka_group_id: str = "ea-intel-worker"
    # Azure Event Hubs(Kafka 호환, DEC-43): SASL_SSL + PLAIN, 사용자 이름 "$ConnectionString", 비밀번호 = 연결 문자열(Key Vault)
    kafka_security_protocol: str = "PLAINTEXT"  # PLAINTEXT | SASL_SSL
    kafka_sasl_mechanism: str = ""
    kafka_sasl_username: str = ""
    kafka_sasl_password: str = ""

    # LLM (LangChain + Anthropic). 키가 없으면 규칙 기반 폴백으로 동작
    anthropic_api_key: str = ""
    llm_model: str = "claude-opus-5-5"
    llm_effort: str = "medium"
    llm_server_fallback: bool = True  # 거절(refusal) 시 서버측 폴백 모델 사용

    # 크롤러 정책
    crawler_user_agent: str = "EA-Intel-Agent/1.0 (+contact: ea-intel-admin)"
    crawler_respect_robots: bool = True
    crawler_block_private_ips: bool = True  # SSRF 방어. 로컬 테스트 픽스처 서버에서만 false
    crawler_min_interval_sec: float = 2.0  # 도메인별 최소 요청 간격
    crawler_max_pages: int = 20
    crawler_timeout_ms: int = 30000
    crawler_allowed_domains: str = ""  # 콤마 구분, 비어 있으면 수집 거부(fail-closed, DEC-42)
    export_dir: str = "./exports"

    # 알림 채널 (선택)
    slack_webhook_url: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    scheduler_enabled: bool = True

    # 실시간 하이브리드 RAG
    embed_provider: str = "hashing"        # hashing | voyage
    embed_dim: int = 512
    voyage_api_key: str = ""
    voyage_model: str = "voyage-multilingual-2"
    dq_min_quality: float = 0.6            # 품질 게이트 임계값(미만은 격리, 색인 제외)
    improve_max_iterations: int = 6        # 데이터 재귀 루프 반복 상한(코드에서 최대 6으로 clamp — CLAUDE.md)
    improve_min_gain: float = 0.01         # 반복을 계속할 최소 개선폭(주 지표)

    # 공식 수치 원천 — 국토교통부 아파트 매매 실거래가(공공데이터포털). 키는 디코딩(Decoding) 인증키
    data_go_kr_service_key: str = ""
    molit_api_url: str = "https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev"
    official_months_back: int = 3          # 동기화·통계 기본 기간(최근 N개월)
    official_sync_districts: str = ""      # 정기 동기화 대상(쉼표, 예: "서울 강남구,서울 서초구"). 비우면 서울 전체

    @property
    def llm_enabled(self) -> bool:
        return bool(self.anthropic_api_key)

    @property
    def allowed_domains(self) -> list[str]:
        return [d.strip().lower() for d in self.crawler_allowed_domains.split(",") if d.strip()]

    @model_validator(mode="after")
    def _check_secrets(self) -> "Settings":
        if self.api_key_readonly and self.api_key_readonly == self.api_key:
            raise ValueError("API_KEY_READONLY는 API_KEY와 달라야 합니다(읽기 전용 키 분리, G-I4)")
        if self.kafka_security_protocol.upper().startswith("SASL") and not self.kafka_sasl_password:
            raise ValueError("KAFKA_SECURITY_PROTOCOL이 SASL이면 KAFKA_SASL_PASSWORD가 필요합니다")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
