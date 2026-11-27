import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import { setUnauthorizedHandler } from './api'
import { loadMe, logout, session, startIdleWatch } from './session'
import './styles.css'

const routes = [
  { path: '/login', component: () => import('./views/LoginView.vue'), meta: { title: '로그인', public: true } },
  { path: '/', component: () => import('./views/DashboardView.vue'), meta: { title: 'Use Case 대시보드' } },
  { path: '/rag', component: () => import('./views/RagView.vue'), meta: { title: '부동산 RAG 질의' } },
  { path: '/quality', component: () => import('./views/QualityView.vue'), meta: { title: '데이터 품질' } },
  { path: '/improve', component: () => import('./views/ImproveView.vue'), meta: { title: '평가·재귀 개선' } },
  { path: '/studio', component: () => import('./views/CrawlStudioView.vue'), meta: { title: '크롤링 스튜디오' } },
  { path: '/jobs', component: () => import('./views/JobsView.vue'), meta: { title: '수집 작업' } },
  { path: '/documents', component: () => import('./views/DocumentsView.vue'), meta: { title: '수집 문서' } },
  { path: '/alerts', component: () => import('./views/AlertsView.vue'), meta: { title: '알림' } },
  { path: '/stakeholders', component: () => import('./views/StakeholdersView.vue'), meta: { title: '이해관계자' } },
  { path: '/sources', component: () => import('./views/SourcesView.vue'), meta: { title: '정기 수집' } },
]

export const router = createRouter({ history: createWebHistory(), routes })

// 인증 가드: 세션이 없으면 로그인 화면으로
router.beforeEach(async (to) => {
  if (to.meta.public) return true
  if (!session.user && !(await loadMe())) return { path: '/login', query: { next: to.fullPath } }
  return true
})
router.afterEach((to) => { document.title = `${to.meta.title} · 대외협력 인텔리전스` })

async function toLogin(reason) {
  if (router.currentRoute.value.meta.public) return
  await logout(reason)
  router.replace({ path: '/login', query: { next: router.currentRoute.value.fullPath } })
}
// 로그인 상태였을 때의 401만 '세션 만료'로 처리(로그인 전 401은 라우터 가드가 원래 목적지와 함께 처리)
setUnauthorizedHandler(() => { if (session.user) toLogin('expired') })
startIdleWatch(() => toLogin('idle'))

createApp(App).use(router).mount('#app')
