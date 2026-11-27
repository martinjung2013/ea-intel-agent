// 원본 Use Case 문서(HTML/PPTX)의 4대 Use Case 정의를 UI 상수로 고정
export const USE_CASES = {
  POLICY: {
    no: 1, cls: 'policy', title: '실시간 정책 및 규제 모니터링',
    overview: '글로벌 및 국내 규제 당국, 국회, 정부 부처의 법안 발의 및 정책 변경 사항을 실시간 수집 및 분석합니다.',
    items: [
      ['AI 검색', '입법 예고, 부처 보도자료, 정책 보고서 자동 스크래핑'],
      ['영향도 평가', '발의된 법안이 비즈니스에 미칠 긍정적·부정적 영향 선제적 파악'],
      ['얼럿 시스템', '핵심 키워드 감지 시 관련 부서 및 임원진 실시간 전송'],
    ],
  },
  GEO_RISK: {
    no: 2, cls: 'risk', title: '글로벌 지정학적 & 거시경제 리스크 감지',
    overview: '공급망, 무역 분쟁, 해외 현지 법인 관련 규제 리스크 등 거시적 위협 요소를 모니터링합니다.',
    items: [
      ['시나리오 플래닝', '미·중 갈등, EU 공급망 실사법 등 주요 이슈별 시나리오 수립'],
      ['오피니언 마이닝', '글로벌 싱크탱크, 유력 언론사의 논조 분석을 통한 리스크 조기 경보'],
      ['위기 대응', '비상 사태 발생 시 커뮤니케이션 가이드라인 및 액션 플랜 연동'],
    ],
  },
  STAKEHOLDER: {
    no: 3, cls: 'stakeholder', title: '이해관계자 맵핑 및 성향 분석',
    overview: '기업 경영에 영향을 미치는 정부 관계자, 국회의원, 시민단체, 학계 등 주요 이해관계자의 성향을 자산화합니다.',
    items: [
      ['네트워크 분석', '이해관계자 간의 관계, 핵심 오피니언 리더(KOL) 식별'],
      ['이력 관리', '과거 발언, 발의 법안, 투표 성향 분석을 통한 접근 전략 맞춤화'],
      ['동향 트래킹', '주요 이해관계자의 최근 관심 의제 및 소셜 미디어 활동 모니터링'],
    ],
  },
  MEDIA: {
    no: 4, cls: '', title: '미디어 톤앤매너 및 여론 동향 분석',
    overview: '기업 관련 뉴스, 소셜 미디어, 커뮤니티 전반의 여론을 실시간으로 파악하여 브랜드 평판을 방어합니다.',
    items: [
      ['감성 분석', '기업 및 브랜드에 대한 긍정·부정 여론 비율 추적'],
      ['이슈 확산 예측', '부정적인 보도나 루머의 확산 속도 및 경로 시뮬레이션'],
      ['효과 측정', '대외 홍보(PR) 캠페인 및 보도자료 배포 후 여론 반전 효과 분석'],
    ],
  },
}
// 원본 HTML의 카드 배치 순서(정책 → 리스크 → 이해관계자 → 미디어)
export const USE_CASE_ORDER = ['POLICY', 'GEO_RISK', 'STAKEHOLDER', 'MEDIA']
export const SENTIMENT_LABEL = { POSITIVE: '긍정', NEUTRAL: '중립', NEGATIVE: '부정' }
export const STATUS_LABEL = {
  PLANNING: '계획 중', AWAITING_APPROVAL: '승인 대기', PLAN_FAILED: '계획 실패', QUEUED: '대기열',
  RUNNING: '실행 중', SUCCEEDED: '완료', FAILED: '실패', CANCELLED: '취소',
}
// 주제(Topic): Use Case(활용 목적)와 직교하는 산업 분류. 원본 4카드는 유지하고 주제로 확장
export const TOPICS = { GENERAL: '일반', REAL_ESTATE: '부동산' }
