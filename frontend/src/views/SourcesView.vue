<template>
  <section class="card">
    <h2>정기 수집 소스</h2>
    <p class="muted">크롤링 스튜디오에서 검증·승인한 명세를 저장하면 cron 일정에 따라 워커가 자동 수집합니다. (사전 승인된 명세이므로 계획 단계 생략)</p>
    <div class="row" style="margin-bottom:10px">
      <div style="flex:0 1 200px"><label>주제</label>
        <select v-model="topic" @change="load">
          <option value="">전체</option>
          <option v-for="(label, code) in TOPICS" :key="code" :value="code">{{ label }}</option>
        </select>
      </div>
    </div>
    <div v-if="error" class="error">{{ error }}</div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>이름</th><th>Use Case</th><th>주제</th><th>URL</th><th>일정(cron)</th><th>최근 실행</th><th>사용</th><th></th></tr></thead>
        <tbody>
          <tr v-for="s in items" :key="s.id">
            <td>{{ s.name }}</td><td>{{ USE_CASES[s.use_case]?.no }}</td>
            <td><span class="tag" :class="'topic-' + s.topic">{{ TOPICS[s.topic] || s.topic }}</span></td>
            <td style="max-width:300px;word-break:break-all">{{ s.spec.url }}</td>
            <td><code>{{ s.schedule_cron || '수동' }}</code></td>
            <td>{{ s.last_run_at ? new Date(s.last_run_at).toLocaleString('ko-KR') : '-' }}</td>
            <td>{{ s.enabled ? '예' : '아니오' }}</td>
            <td style="white-space:nowrap">
              <button @click="run(s.id)" :disabled="!session.user?.can_execute">지금 실행</button>
              <button class="danger" @click="remove(s.id)">삭제</button>
            </td>
          </tr>
          <tr v-if="!items.length"><td colspan="8" class="muted">등록된 소스가 없습니다.</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api'
import { TOPICS, USE_CASES } from '../constants'
import { session } from '../session'

const router = useRouter()
const items = ref([])
const topic = ref('')
const error = ref('')
async function load() { try { items.value = await api.sources({ topic: topic.value }) } catch (e) { error.value = e.message } }
async function run(id) { try { await api.runSource(id); router.push('/jobs') } catch (e) { error.value = e.message } }
async function remove(id) { if (confirm('소스를 삭제할까요?')) { await api.deleteSource(id); await load() } }
onMounted(load)
</script>
