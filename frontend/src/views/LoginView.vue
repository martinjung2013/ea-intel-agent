<template>
  <section class="card" style="max-width:420px;margin:30px auto">
    <h2>로그인 (본인 확인)</h2>
    <p class="muted">대외협력 인텔리전스는 본인 확인된 사용자만 이용할 수 있습니다.
      <span v-if="meta?.rule_mode_requires_user">현재 LLM 키가 없는 <strong>규칙 엔진 모드</strong>로, 수집 실행은 로그인한 분석가·관리자만 가능합니다.</span>
    </p>
    <div v-if="session.reason === 'idle'" class="warn">{{ minutes }}분 동안 사용하지 않아 자동 로그아웃되었습니다.</div>
    <div v-else-if="session.reason === 'expired'" class="warn">세션이 만료되었습니다. 다시 로그인하세요.</div>
    <form @submit.prevent="submit">
      <label for="u">아이디</label>
      <input id="u" v-model="username" autocomplete="username" required />
      <label for="p" style="margin-top:10px">비밀번호</label>
      <input id="p" v-model="password" type="password" autocomplete="current-password" required />
      <button type="submit" style="margin-top:14px;width:100%" :disabled="busy">{{ busy ? '확인 중…' : '로그인' }}</button>
    </form>
    <div v-if="error" class="error">{{ error }}</div>
    <p class="muted" style="margin-top:12px">{{ minutes }}분 동안 활동이 없으면 세션이 자동 종료됩니다.</p>
  </section>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api'
import { loadMe, session } from '../session'

const router = useRouter()
const route = useRoute()
const username = ref('')
const password = ref('')
const busy = ref(false)
const error = ref('')
const meta = ref(null)
const minutes = computed(() => Math.round((meta.value?.session_idle_ttl_sec || 1200) / 60))

onMounted(async () => { try { meta.value = await api.meta() } catch { /* noop */ } })

async function submit() {
  busy.value = true; error.value = ''
  try {
    await api.login(username.value, password.value)
    password.value = ''
    session.reason = ''
    await loadMe()
    router.replace(typeof route.query.next === 'string' && route.query.next.startsWith('/') ? route.query.next : '/')
  } catch (e) {
    error.value = e.message
  } finally { busy.value = false }
}
</script>
