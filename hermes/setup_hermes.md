# Hermes Agent 연동 가이드

Hermes는 **대화형 게이트웨이(Telegram/Slack) + 스케줄 브리핑** 계층을 담당하고,
수집·분석·저장은 본 시스템(FastAPI + LangGraph 워커)이 담당한다. 둘은 MCP로만 연결된다.

```
[임원/팀 Telegram·Slack] ⇄ Hermes Gateway ⇄ (MCP) ea-intel 서버 ⇄ REST API ⇄ PostgreSQL/Redis/Kafka
```

## 1. 설치 (WSL2 권장)
```bash
curl -fsSL https://hermes-agent.nousresearch.com/install.sh | bash
hermes setup
```

## 2. 비밀값
`~/.hermes/.env` 에만 기록 (저장소/설정 파일에 평문 금지)
```
EA_API_KEY=<백엔드 API_KEY와 동일한 값>
```

## 3. MCP 서버 등록
`config.mcp.example.yaml`의 `mcp_servers` 블록을 `~/.hermes/config.yaml`에 병합 후:
```bash
hermes mcp test ea-intel
```

## 4. 지시 파일 · 스킬
```bash
cp AGENTS.md <Hermes 작업 디렉터리>/AGENTS.md
mkdir -p ~/.hermes/skills/ea-intel && cp -r skills/ea-intel/daily-briefing ~/.hermes/skills/ea-intel/
```

## 5. 정기 브리핑 (평일 08:30 KST, Slack 홈 채널)
```bash
hermes cron create "30 8 * * 1-5" --timezone Asia/Seoul \
  "대외협력 일일 브리핑을 작성해줘" --skill ea-daily-briefing --deliver slack --name "ea-daily-briefing"
hermes cron list
```

## 6. 게이트웨이
```bash
hermes gateway setup     # Telegram/Slack 봇 토큰 입력 (Project Luciel A2A 봇과 다른 토큰)
hermes gateway status
```

## 역할 분리 원칙
| 기능 | 담당 |
|---|---|
| 크롤링 실행·재시도·DLQ | 백엔드 워커(Kafka) |
| 정기 수집 스케줄(cron) | 백엔드 워커 스케줄러 (`sources.schedule_cron`) |
| 실시간 알림 푸시 | 백엔드 노티파이어(Slack/Telegram webhook) |
| 대화형 질의·요약 브리핑·임원 Q&A | Hermes (MCP 조회 도구) |
| 수집 실행 승인 | Web UI (원격 게이트웨이에서는 `approve_crawl` 제외) |
