<template>
  <section class="card">
    <h2>수집 작업</h2>
    <div class="row" style="margin-bottom:10px">
      <div style="flex:0 1 220px"><label>상태</label>
        <select v-model="statusFilter" @change="load">
          <option value="">전체</option>
          <option v-for="(v, k) in STATUS_LABEL" :key="k" :value="k">{{ v }}</option>
        </select>
      </div>
      <button class="secondary" style="flex:0 0 auto" @click="load">새로고침</button>
    </div>
    <div v-if="error" class="error">{{ error }}</div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>생성</th><th>대상</th><th>Use Case</th><th>상태</th><th>진행</th><th>수집/신규/알림</th><th>요청자</th><th></th></tr></thead>
        <tbody>
          <tr v-for="j in items" :key="j.id">
            <td>{{ fmt(j.created_at) }}</td>
            <td style="max-width:280px;word-break:break-all">{{ j.spec?.url }}</td>
            <td>{{ USE_CASES[j.use_case]?.no || '-' }}</td>
            <td><span class="badge" :class="'st-' + j.status">{{ STATUS_LABEL[j.status] }}</span>
              <div v-if="j.error" class="muted" style="color:var(--risk-text)">{{ j.error }}</div></td>
            <td style="min-width:90px"><div class="progress"><div :style="{ width: j.progress + '%' }" /></div></td>
            <td>{{ j.item_count }} / {{ j.new_count }} / {{ j.alert_count }}</td>
            <td>{{ j.requested_by }}</td>
            <td style="white-space:nowrap">
              <a v-if="j.status === 'SUCCEEDED'" :href="api.exportUrl(j.id)">파일</a>
              <button v-if="j.status === 'AWAITING_APPROVAL'" :disabled="!canExec" @click="act(api.approve, j.id)">승인</button>
              <button v-if="['AWAITING_APPROVAL', 'QUEUED'].includes(j.status)" class="secondary" @click="act(api.cancel, j.id)">취소</button>
              <button v-if="['SUCCEEDED', 'FAILED'].includes(j.status)" class="secondary" :disabled="!canExec" @click="act(api.approve, j.id)">재실행</button>
            </td>
          </tr>
          <tr v-if="!items.length"><td colspan="8" class="muted">작업이 없습니다. 크롤링 스튜디오에서 새 작업을 만드세요.</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api } from '../api'
import { STATUS_LABEL, USE_CASES } from '../constants'
import { session } from '../session'

const canExec = computed(() => !!session.user?.can_execute)

const items = ref([])
const statusFilter = ref('')
const error = ref('')
let timer
const fmt = (s) => new Date(s).toLocaleString('ko-KR')
async function load(background = false) {
  try { items.value = (await api.jobs({ status: statusFilter.value, limit: 100 }, { background })).items; error.value = '' }
  catch (e) { error.value = e.message }
}
async function act(fn, id) {
  try { await fn(id); await load() } catch (e) { error.value = e.message }
}
onMounted(() => { load(); timer = setInterval(() => load(true), 5000) })
onUnmounted(() => clearInterval(timer))
</script>
