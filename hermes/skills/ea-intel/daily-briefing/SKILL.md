---
name: ea-daily-briefing
description: 대외협력 인텔리전스 일일 브리핑(정책·리스크·이해관계자·여론)을 ea-intel MCP 도구로 생성
version: 1.0.0
metadata:
  hermes:
    tags: [external-affairs, intelligence, briefing, korean]
    category: ea-intel
---

# 대외협력 일일 브리핑

## 언제 쓰나
- 매일 아침 임원·대외협력팀 브리핑, 또는 사용자가 "오늘 대외 동향", "리스크 브리핑"을 요청할 때.

## 절차
1. `dashboard_summary(days=1)` 호출 → KPI와 Use Case별 건수·감성·상위 키워드 확보.
2. `list_alerts(status="OPEN", limit=10)` 호출 → 미확인 알림 확보(심각도 CRITICAL/HIGH 우선).
3. Use Case마다 `search_documents(use_case=<UC>, min_impact=50, limit=3)` 호출 → 영향도 높은 문서 3건.
4. 이해관계자 변동이 필요하면 `stakeholder_network(days=7)`로 KOL 상위 5명 확인.
5. AGENTS.md의 출력 형식으로 한국어 브리핑 작성. 모든 항목에 원문 링크 포함.

## 주의
- 이 스킬은 조회만 한다. `plan_crawl`/`approve_crawl`을 호출하지 않는다.
- 문서가 0건이면 "수집된 신규 문서 없음"이라고 쓰고 추정 내용을 만들지 않는다.

## 검증
- 브리핑의 건수가 `dashboard_summary` 값과 일치하는지 확인.
- 링크가 없는 항목이 없는지 확인.
