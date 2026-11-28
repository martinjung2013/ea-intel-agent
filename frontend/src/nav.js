// 사이드 메뉴 정의(단일 원천). 흐름: 라우터 경로 → 그룹(접이식) → SideNav 렌더 → 시험이 경로 누락·중복을 검사
// 그룹에 items가 있으면 접이식, 없으면 단일 링크다.
export const NAV = [
  { key: 'home', label: '홈', icon: 'home', to: '/' },
  {
    key: 'start', label: '시작하기', icon: 'rocket',
    items: [
      { to: '/rag', label: '부동산 RAG 질의' },
      { to: '/studio', label: '크롤링 스튜디오' },
    ],
  },
  {
    key: 'data', label: '데이터', icon: 'database',
    items: [
      { to: '/documents', label: '수집 문서' },
      { to: '/quality', label: '데이터 품질' },
      { to: '/stakeholders', label: '이해관계자' },
    ],
  },
  {
    key: 'ops', label: '운영', icon: 'gear',
    items: [
      { to: '/jobs', label: '수집 작업' },
      { to: '/sources', label: '정기 수집' },
      { to: '/alerts', label: '알림' },
    ],
  },
  {
    key: 'improve', label: '개선', icon: 'chart',
    items: [{ to: '/improve', label: '평가·재귀 개선' }],
  },
]

// 라우터가 가진 로그인 후 화면 경로(시험이 NAV와 대조한다)
export const ROUTE_PATHS = ['/', '/rag', '/quality', '/improve', '/studio', '/jobs', '/documents', '/alerts', '/stakeholders', '/sources']

// 경로가 속한 그룹 키
export function groupOf(path) {
  const g = NAV.find((x) => x.items && x.items.some((i) => i.to === path))
  return g ? g.key : null
}
