# 부동산 실시간 하이브리드 RAG · 웹크롤링 AI 에이전트

> **목적(v2.0)**: 부동산 정보를 실시간으로 수집해 하이브리드 RAG를 구축하고, 데이터 품질 향상·데이터 생성·재귀 개선 프로세스를 통해 정보의 정확성을 높인다.
> 4축 MECE: ① 수집 → ② 품질 게이트 → ③ 하이브리드 RAG(근거·관련성 검증) → ④ 평가셋 생성·재귀 개선 → (①~③로 환류)


영상 「누구나 3분만에 모든 웹사이트 크롤링하는 레전드 방법 | AI에이전트」의 **자연어 요청 → 요소 지정 → 계획(Plan) → 실행 → CSV** 흐름을
조직용 서비스로 제품화하고, `대외협력_인텔리전스_UseCase.html`의 **4대 Use Case**(정책·규제 / 지정학 리스크 / 이해관계자 / 미디어 여론)
분석·알림·대시보드를 같은 UI로 제공한다.

```
Vue3 SPA ─┐                          ┌─ Planning Graph (LangGraph) ─┐
Hermes ── MCP Server ── FastAPI ─────┤                              ├─ Claude(claude-opus-5-5) / 규칙 엔진 폴백
Claude Code ┘            │  Kafka ── Worker ── Execution Graph ──────┘
                         └─ PostgreSQL · Redis           └─ Playwright / BeautifulSoup
```

## 빠른 시작
```bash
cp .env.example .env            # POSTGRES_PASSWORD 등 입력 (커밋 금지)
docker compose up -d --build    # 포트 충돌 시: WEB_PORT=18080 docker compose up -d
# Web http://localhost:8080 · API http://localhost:8000/docs · MCP http://localhost:8765/mcp
```
로컬 개발·테스트: [docs/04_개발/01_개발_표준_가이드.md](docs/04_개발/01_개발_표준_가이드.md)

## 로그인·세션
- 첫 기동 시 `.env`의 `ADMIN_USERNAME`/`ADMIN_PASSWORD`로 관리자 생성 → 로그인 후 사용자 추가
- 20분 동안 활동이 없으면 자동 로그아웃(서버 세션도 만료)
- LLM 키가 없는 규칙 엔진 모드에서는 로그인한 분석가·관리자만 수집을 실행할 수 있음(API 키는 조회만)

## 산출물
[docs/00_산출물_체계_및_색인.md](docs/00_산출물_체계_및_색인.md) — 기획·분석·설계·개발·테스트·배포·검증·운영 8단계

## 테스트
```bash
cd backend && PYTHONUTF8=1 .venv/Scripts/python -m pytest -q     # 74 passed (브라우저·인증·보안·RAG·연동 경계·허용목록·robots 포함)
cd mcp_server && python -m pytest -q test_mcp_tools.py              # 5 passed
cd frontend && npm test && npm run build                            # 8 passed
# E2E — docker compose 기동 상태에서(실제 인프라, 대역 없음)
docker exec -i ea-intel-mcp-1 python - < e2e/agent_flow.py          # 챗봇 도구 경로 A2~A10 (9건)
EA_WEB_URL=http://127.0.0.1:<WEB_PORT> backend/.venv/Scripts/python -m pytest -q e2e/test_e2e_web.py   # 웹 W1~W3
```
