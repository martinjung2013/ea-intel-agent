# 01. 요구사항 추적표 (RTM)

원천(영상 V·Use Case U) → 요구사항 → 설계 → 구현 → 테스트 → 상태

| 요구 | 원천 | 설계 | 구현 | 테스트 | 상태 |
|---|---|---|---|---|---|
| FR-01 자연어 요청 | V1,V6,V7 | 에이전트 §3 parse_request | `planning_graph.parse_request/_rule_parse`, 스튜디오 ① | TC-12 | 충족 |
| FR-02 선택자·속성 | V2,V4 | 에이전트 §2 | `extractor`, 스튜디오 ② | TC-01~03 | 충족 |
| FR-03 선택자 추론 | V2 | 에이전트 §3 infer | `selectors.infer_selectors/heuristic_selectors` | TC-10, TC-12, ST-03 | 충족(LLM 품질 평가 잔여) |
| FR-04 미리보기 | V3 | 인터페이스 `/crawl/preview` | `routes.crawl_preview`, 선택자 검증 버튼 | TC-04, TC-12 | 충족 |
| FR-05 페이지네이션 | V5,V6 | 에이전트 §2 | `fetcher._crawl_browser`, `crawl_pages` | TC-14(url_param), TC-16(more), ST-04(next) | 충족 |
| FR-06 헤드리스/렌더링 | V7 | UI §2 | `spec.headless/render` | TC-16, ST-04 | 충족 |
| FR-07 계획·승인 | V9,V10 | 에이전트 §7 | `create_plan/approve_job`, 스튜디오 ④ | TC-12~14, TC-18 | 충족 |
| FR-08 CSV/JSON | V8 | 데이터 §6 | `export.py`, `/jobs/{id}/export` | TC-06, TC-14, TC-16 | 충족 |
| FR-09 정기 수집 | V14 | 이벤트 §1, 데이터 §5 | `worker.scheduler`, `SourcesView` | TC-15(cron 검증) | 충족(스케줄 장기 실행 검증은 운영 하이퍼케어) |
| FR-10 Use Case 분류 | U1~4 | 에이전트 §5,6 | `analysis` | TC-07, TC-14 | 충족 |
| FR-11 감성·영향도 | U1,U4 | 에이전트 §6 | `analysis` | TC-07, TC-08, ST-07 | 충족 |
| FR-12 키워드·요약·이해관계자 | U2,U3 | 에이전트 §5 | `analysis`, `persist` | TC-07 | 충족 |
| FR-13 중복 방지 | Q | 데이터 §3 | `url_hash` UNIQUE, `extract_dedup` | TC-04, TC-14(재실행 신규 0) | 충족 |
| FR-14 이해관계자 관리 | U3 | 데이터 §1 | `/stakeholders`, `StakeholdersView` | (수동) | 충족 |
| FR-15 네트워크·KOL | U3 | 인터페이스 | `/stakeholders/network` | (수동) | 충족 |
| FR-16 감성 추이 | U4 | UI SCR-01 | `dashboard_summary.trend` | TC-14, ST-08 | 충족 |
| FR-17 확산 예측 모델 | U2,U4 | 정의서 §3 | — | — | 2단계(범위 외) |
| FR-18 알림 규칙 | U1 | 인터페이스 | `/alert-rules`, `evaluate_rules` | TC-09 | 충족 |
| FR-19 알림 생성·전송 | U1,U2 | 이벤트 `ea.alert.created` | `execution_graph.alert`, `notify_external` | TC-14 | 충족(외부 발송 실연동 잔여) |
| FR-20 대시보드(원본 UI) | U(UI) | UI §1 | `DashboardView`, `UseCaseCard` | TC-19~22, ST-08 | 충족 |
| FR-21 MCP 도구 | T | 인터페이스 §3 | `mcp_server/server.py` | TC-18, ST-07 | 충족 |
| FR-22 Hermes | T | 인터페이스 §4 | `hermes/*` | (설정 산출물) | 충족(Hermes 설치 환경 실연동 잔여) |
| FR-23 로그인·역할 | 보안 점검 S1 | 보안 §5 | `app/auth.py`, `/api/auth/*`, `LoginView` | TC-23, TC-27 | 충족 |
| FR-24 규칙모드 본인확인 | 사용자 요청 | 보안 §5 | `require_execution` | TC-28, 배포 검증 | 충족 |
| FR-25 20분 유휴 만료 | 사용자 요청 | 보안 §5 | Redis 슬라이딩 TTL, `X-Background-Poll`, `session.js` | TC-25, TC-26, TC-35~38, 배포(TTL 1197/1200) | 충족 |
| FR-26 부동산 주제 | 사용자 요청 | 검토서 04 | `topic` 컬럼·사전·필터·규칙 | TC-29, 배포 검증 | 충족 |
| NFR-15/16 보안 강화 | 보안 점검 | 보안 점검 보고서 | 다수 | TC-24, 31~34 | 충족 |
| FR-27 실시간 색인 | 목적 ① | 아키텍처 §6 | `execution_graph.index`, `rag/indexer.py` | TC-41, 정확성 검증 | 충족 |
| FR-28 부동산 사실 | 목적 ① | 데이터 §9 | `rag/facts.py` | TC-40 | 충족 |
| FR-29 메뉴 제외 선택자 | 목적 ① | 에이전트 §3 | `agent/selectors.py` | TC-46, 실데이터 | 충족 |
| FR-30~32 품질 게이트 | 목적 ② | 데이터 §9 | `rag/quality.py`, `/api/quality/*` | TC-39, 41, 46 | 충족 |
| FR-33 하이브리드 검색 | 목적 ③ | 아키텍처 §6 | `rag/retriever.py`, pgvector | TC-42, 배포(pgvector 370) | 충족 |
| FR-34 근거 검증 | 목적 ③ | 에이전트 §9 | `answer_graph.verify` | TC-42, 43 | 충족 |
| FR-35 관련성 게이트·재시도 | 목적 ③ | 에이전트 §9 | `answer_graph.generate/broaden` | TC-43, 정확성 §3 | 충족 |
| FR-36 데이터 생성 | 목적 ④ | 에이전트 §11 | `rag/evaluation.generate_items`, 피드백 | TC-42, 44, 45 | 충족(골든셋 미확보) |
| FR-37 정확성 지표 | 목적 ④ | 에이전트 §10 | `rag/evaluation.evaluate` | TC-44, 45 | 충족 |
| FR-38 재귀 개선 | 목적 ④ | 에이전트 §10 | `rag/improve_graph.py` | TC-44, 정확성 §2 | 충족 |
| FR-39 설정 승인 반영 | 목적 ④ | 인터페이스 §6 | `/api/rag/configs/{id}/promote` | TC-44 | 충족 |
| FR-40~41 공식 동기화·품질 | 사용자 요청(v2.1) | 데이터 §10 | `official/molit.py`, `official/service.sync` | TC-47, 48, 50 | 충족(실키 연동 잔여) |
| FR-42~44 공식 우선·교차검증·고지 | 사용자 요청(v2.1) | 에이전트 §12 | `answer_graph.official/official_answer` | TC-51~53 | 충족 |
| FR-45 공식 수치 평가 | 사용자 요청(v2.1) | 에이전트 §12 | `evaluation._official_items`, `use_official` | TC-54 | 충족 |
| FR-46 전국 법정동코드 | 사용자 요청(v2.2) | 데이터 §10.1 | `official/lawd_codes.py`(생성), `official/regions.py`, `scripts/gen_lawd_codes.py` | TC-55, 56 | 충족 |
| NFR-17 정확성 목표 | 목적 | 목적 검증 §4 | — | 정확성 검증 보고서 | 조건부 충족(합성 평가셋) |
| NFR-06 at-least-once·멱등 | — | 이벤트 §2 | `worker.consume`, `run_job` 상태 가드 | ST-05 | 충족 |
| NFR-07 LLM 폴백 | — | 에이전트 §6 | `llm.structured` → 규칙 | 전 테스트(LLM off) | 충족 |
| NFR-08 robots·레이트리밋 | — | 법적검토 §2 | `policy.py` | TC-11, TC-17 | 충족 |
| NFR-09 비밀 관리 | — | 보안 §2 | `.gitignore`, `.env.example`, gitleaks | CI | 충족 |
| NFR-10 감사 로그 | — | 데이터 §3 | `audit_logs` | TC-14, ST-06 | 충족 |
| NFR-11 콘솔형 레이아웃(v2.4 개정) | 사용자 결정 2026-11-29 | UI §7 | `App.vue`, `components/AppHeader·SideNav·HeroBanner·LinkCard·Icon.vue`, `nav.js`, `styles.css` | `tests/layout.spec.js` 7건, E2E W1~W3, 화면 확인(홈·품질·RAG) | 충족 |
| NFR-13 관측성 | — | 운영 §2 | `/health`, `/ready` | ST-02 | 충족 |
| NFR-14 자동화 테스트 | — | 테스트 계획 | CI | 전체 | 충족 |

| FR-44 공식 자료 없으면 보류 (v2.2 개정) | DEC-42 | 에이전트 §13, 아키텍처 §8 | `answer_graph.answer` official_missing 분기 | TC-52, TC-64, E2E A6 | 충족 |
| FR-47 허용목록 fail-closed·기본 목록·robots 준수 | DEC-42 | 보안 §1, 수집대상 검토 §4 | `crawler.policy.check_target`·`fetch_robots`·`robots_allows`, `docker-compose.yml` 기본값 | TC-57, TC-58, TC-67~80, 런타임 R9·§3.3 | 충족 |
| FR-48 내부 식별자 질의 거부 | DEC-42, SUNMON T-31 | 인터페이스 §6, 보안 §1 | `rag.boundary`, `rag_routes.rag_ask` | TC-59~62, E2E A7·A8·A10 | 충족 |
| FR-49 응답 분류·비신뢰 필드 | DEC-42, SUNMON T-30 | 인터페이스 §3·§6 | `answer_graph.answer`, MCP `ask_realestate` | TC-63, TC-65, E2E A5 | 충족 |
| FR-50 MCP 거부 사유 전달 | DEC-42 | 인터페이스 §3 | MCP `ApiError`, `ask_realestate` | TC-66, E2E A7 | 충족 |
| NFR-21 SUNMON 상호 미호출 | DEC-42 | 아키텍처 §8 | (SUNMON) `test_rag_boundary`, `test_rag_boundary_live` | SUNMON U·S 4건, Live 2건 | 충족 |
**커버리지**(v2.2 갱신 2026-11-27: FR-47~50·NFR-21 추가, FR-44 개정): 기능 요구 39건 중 M 34건 전부 구현·테스트 연결, S 4건 구현(FR-14·15는 수동 확인), C 1건(FR-17) 2단계. NFR-17(정확성)은 전문가 골든셋 확보 후 최종 판정.
