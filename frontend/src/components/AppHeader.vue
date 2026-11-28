<template>
  <!-- 상단 헤더. 흐름: [메뉴 토글] 로고·제품명 → 영역 선택 → 검색(Enter → search 이벤트) → 사용자·남은 세션 시간·로그아웃 -->
  <header class="app-header">
    <button class="icon-btn menu-toggle" aria-label="메뉴 열기·닫기" @click="$emit('toggle-nav')"><Icon name="menu" /></button>
    <RouterLink to="/" class="brand" data-test="brand">
      <span class="brand-mark" aria-hidden="true"><i /><i /><i /><i /></span>
      <span class="brand-name">EA Intelligence</span>
    </RouterLink>
    <button class="area" data-test="area" type="button">부동산 RAG 콘솔 <Icon name="chevron" :size="16" /></button>
    <label class="search">
      <Icon name="search" :size="18" />
      <input v-model="q" type="search" placeholder="문서 검색..." aria-label="문서 검색" @keydown.enter="submit" />
    </label>
    <div v-if="user" class="user">
      <span class="who"><strong>{{ user.username }}</strong> · {{ ROLE_LABEL[user.role] || user.role }}</span>
      <span class="timer" :class="{ soon: soon }" title="자동 로그아웃까지 남은 시간">{{ remaining }}</span>
      <button class="ghost" @click="$emit('logout')">로그아웃</button>
    </div>
  </header>
</template>

<script setup>
import { ref } from 'vue'
import Icon from './Icon.vue'

defineProps({ user: { type: Object, default: null }, remaining: { type: String, default: '' }, soon: Boolean })
const emit = defineEmits(['search', 'logout', 'toggle-nav'])
const ROLE_LABEL = { admin: '관리자', analyst: '분석가', viewer: '열람자', service: '서비스' }
const q = ref('')
// 검색어가 있으면 상위(App)가 수집 문서 화면으로 이동한다
function submit() { if (q.value.trim()) emit('search', q.value.trim()) }
</script>
