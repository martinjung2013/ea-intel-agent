<template>
  <div class="wrap">
    <header class="hero">
      <div class="hero-top">
        <div>
          <h1>대외협력 인텔리전스 Use Case</h1>
          <div class="subtitle">AI 및 데이터 기반의 리스크 관리 및 거버넌스 강화 체계 구축</div>
        </div>
        <div v-if="session.user" class="userbox">
          <div><strong>{{ session.user.username }}</strong> · {{ ROLE_LABEL[session.user.role] || session.user.role }}</div>
          <div :class="{ soon: session.remainingSec <= 120 }">
            자동 로그아웃까지 {{ mmss }}
          </div>
          <button class="secondary" style="margin-top:4px;padding:3px 10px" @click="onLogout">로그아웃</button>
        </div>
      </div>
      <nav class="tabs" v-if="session.user">
        <RouterLink to="/" exact-active-class="router-link-active">대시보드</RouterLink>
        <RouterLink to="/rag">RAG 질의</RouterLink>
        <RouterLink to="/quality">데이터 품질</RouterLink>
        <RouterLink to="/improve">평가·재귀 개선</RouterLink>
        <RouterLink to="/studio">크롤링 스튜디오</RouterLink>
        <RouterLink to="/jobs">수집 작업</RouterLink>
        <RouterLink to="/documents">수집 문서</RouterLink>
        <RouterLink to="/alerts">알림</RouterLink>
        <RouterLink to="/stakeholders">이해관계자</RouterLink>
        <RouterLink to="/sources">정기 수집</RouterLink>
      </nav>
    </header>
    <div v-if="session.user && !session.user.can_execute" class="warn">
      현재 계정으로는 수집 계획·실행을 할 수 없습니다(조회 전용이거나, LLM 키가 없는 규칙 엔진 모드에서 본인 확인 사용자가 아님).
    </div>
    <RouterView />
    <p class="muted" style="text-align:center;margin-top:30px">
      AI 분류·점수는 판단 보조용 추정치입니다. 원문 링크로 사실을 확인하세요.
      <span v-if="meta"> · LLM: {{ meta.llm_enabled ? meta.llm_model : '규칙 엔진(오프라인, 본인 확인 사용자만 실행)' }} · 버스: {{ meta.kafka ? 'Kafka' : '인메모리' }}</span>
    </p>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from './api'
import { logout, session } from './session'

const ROLE_LABEL = { admin: '관리자', analyst: '분석가', viewer: '열람자', service: '서비스' }
const router = useRouter()
const meta = ref(null)
const mmss = computed(() => {
  const s = session.remainingSec
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
})
async function onLogout() {
  await logout('')
  router.replace('/login')
}
onMounted(async () => { try { meta.value = await api.meta() } catch { /* 백엔드 미기동 */ } })
</script>
