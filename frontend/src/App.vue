<template>
  <!-- 앱 셸. 흐름: 로그인 전(공개 경로)은 본문만 → 로그인 후 상단 헤더 + 왼쪽 접이식 메뉴 + 본문(RouterView) + 하단 안내 -->
  <div class="app" :class="{ 'nav-open': navOpen, 'no-shell': !session.user }">
    <AppHeader :user="session.user" :remaining="mmss" :soon="session.remainingSec <= 120"
               @search="onSearch" @logout="onLogout" @toggle-nav="navOpen = !navOpen" />
    <div class="app-body">
      <SideNav v-if="session.user" :current="route.path" @click="navOpen = false" />
      <main class="app-main">
        <div v-if="session.user && !session.user.can_execute" class="warn">
          현재 계정으로는 수집 계획·실행을 할 수 없습니다(조회 전용이거나, LLM 키가 없는 규칙 엔진 모드에서 본인 확인 사용자가 아님).
        </div>
        <RouterView />
        <p class="muted footer-note">
          AI 분류·점수는 판단 보조용 추정치입니다. 원문 링크로 사실을 확인하세요.
          <span v-if="meta"> · LLM: {{ meta.llm_enabled ? meta.llm_model : '규칙 엔진(오프라인, 본인 확인 사용자만 실행)' }} · 버스: {{ meta.kafka ? 'Kafka' : '인메모리' }}</span>
        </p>
      </main>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from './api'
import AppHeader from './components/AppHeader.vue'
import SideNav from './components/SideNav.vue'
import { logout, session } from './session'

const router = useRouter()
const route = useRoute()
const meta = ref(null)
const navOpen = ref(false) // 좁은 화면에서 사이드 메뉴 열림 여부
const mmss = computed(() => {
  const s = session.remainingSec
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
})
// 헤더 검색 → 수집 문서 화면(검색어 전달)
function onSearch(q) { router.push({ path: '/documents', query: { q } }) }
async function onLogout() {
  await logout('')
  router.replace('/login')
}
onMounted(async () => { try { meta.value = await api.meta() } catch { /* 백엔드 미기동 */ } })
</script>
