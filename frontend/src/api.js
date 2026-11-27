// REST API 클라이언트. 개발 시 Vite 프록시, 운영 시 Nginx 리버스 프록시로 /api 동일 출처 호출
// 세션은 HttpOnly 쿠키(자바스크립트로 읽을 수 없음)로 전달된다.
const BASE = import.meta.env.VITE_API_BASE || ''

// 401 발생 시 앱이 로그인 화면으로 이동하도록 콜백 등록
let onUnauthorized = () => {}
export function setUnauthorizedHandler(fn) { onUnauthorized = fn }

// 마지막으로 서버 세션을 연장한 시각(사용자 요청만 연장, 자동 폴링은 연장하지 않음)
export const sessionClock = { lastTouch: Date.now() }

async function req(method, path, body, params, { background = false } = {}) {
  const qs = params
    ? '?' + new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString()
    : ''
  const headers = {}
  if (body) headers['Content-Type'] = 'application/json'
  if (background) headers['X-Background-Poll'] = '1'
  const res = await fetch(BASE + path + qs, {
    method, headers, credentials: 'same-origin', body: body ? JSON.stringify(body) : undefined,
  })
  if (res.status === 401 && !path.startsWith('/api/auth/login')) onUnauthorized()
  if (!res.ok) {
    let msg = `${res.status}`
    try { const j = await res.json(); msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail) } catch { /* noop */ }
    const err = new Error(msg)
    err.status = res.status
    throw err
  }
  if (!background) sessionClock.lastTouch = Date.now()
  return res.status === 204 ? null : res.json()
}

const BG = { background: true }

export const api = {
  meta: () => req('GET', '/api/meta'),
  login: (username, password) => req('POST', '/api/auth/login', { username, password }),
  logout: () => req('POST', '/api/auth/logout'),
  me: (opts) => req('GET', '/api/auth/me', null, null, opts),
  dashboard: (days = 14, opts) => req('GET', '/api/dashboard/summary', null, { days }, opts),
  plan: (request, spec) => req('POST', '/api/agent/plan', { request, spec }),
  preview: (spec) => req('POST', '/api/crawl/preview', { spec }),
  jobs: (params, opts) => req('GET', '/api/jobs', null, params, opts),
  job: (id) => req('GET', `/api/jobs/${id}`),
  jobStatus: (id) => req('GET', `/api/jobs/${id}/status`, null, null, BG),
  approve: (id, spec) => req('POST', `/api/jobs/${id}/approve`, spec ? { spec } : {}),
  cancel: (id) => req('POST', `/api/jobs/${id}/cancel`),
  exportUrl: (id) => `${BASE}/api/jobs/${id}/export`,
  documents: (params) => req('GET', '/api/documents', null, params),
  documentsCsvUrl: (params) =>
    `${BASE}/api/documents/export.csv?` + new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString(),
  alerts: (params) => req('GET', '/api/alerts', null, params),
  ack: (id) => req('POST', `/api/alerts/${id}/ack`),
  rules: () => req('GET', '/api/alert-rules'),
  createRule: (r) => req('POST', '/api/alert-rules', r),
  deleteRule: (id) => req('DELETE', `/api/alert-rules/${id}`),
  sources: (params) => req('GET', '/api/sources', null, params),
  createSource: (s) => req('POST', '/api/sources', s),
  deleteSource: (id) => req('DELETE', `/api/sources/${id}`),
  runSource: (id) => req('POST', `/api/sources/${id}/run`),
  stakeholders: () => req('GET', '/api/stakeholders'),
  createStakeholder: (s) => req('POST', '/api/stakeholders', s),
  network: (days = 90) => req('GET', '/api/stakeholders/network', null, { days }),
  // 실시간 하이브리드 RAG · 품질 · 개선
  ask: (question, region) => req('POST', '/api/rag/ask', { question, region: region || null }),
  feedback: (id, rating, correction) => req('POST', `/api/rag/queries/${id}/feedback`, { rating, correction }),
  ragQueries: () => req('GET', '/api/rag/queries'),
  qualitySummary: () => req('GET', '/api/quality/summary'),
  qualityDocs: (status) => req('GET', '/api/quality/documents', null, { status }),
  release: (id) => req('POST', `/api/quality/documents/${id}/release`),
  reindex: () => req('POST', '/api/rag/reindex'),
  evalGenerate: (n) => req('POST', '/api/eval/generate', null, { n }),
  evalItems: (origin) => req('GET', '/api/eval/items', null, { origin }),
  evalRun: () => req('POST', '/api/eval/run'),
  improveRun: () => req('POST', '/api/improve/run'),
  improveRuns: (opts) => req('GET', '/api/improve/runs', null, null, opts),
  ragConfigs: () => req('GET', '/api/rag/configs'),
  promote: (id) => req('POST', `/api/rag/configs/${id}/promote`),
  officialSummary: () => req('GET', '/api/official/summary'),
  officialSync: (districts, months) => req('POST', '/api/official/sync', { districts, months }),
}

// 수집된 링크는 신뢰할 수 없는 데이터 — http(s)만 링크로 허용(javascript: 등 차단)
export function safeUrl(u) {
  try {
    const p = new URL(u)
    return p.protocol === 'http:' || p.protocol === 'https:' ? p.href : null
  } catch { return null }
}
