<template>
  <section>
    <div class="card section risk">
      <h2>실시간 알림</h2>
      <div class="row" style="margin-bottom:10px">
        <div style="flex:0 1 200px"><label>상태</label>
          <select v-model="status" @change="load"><option value="OPEN">미확인</option><option value="ACKED">확인</option><option value="">전체</option></select>
        </div>
      </div>
      <div v-if="error" class="error">{{ error }}</div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>시각</th><th>심각도</th><th>내용</th><th>원문</th><th></th></tr></thead>
          <tbody>
            <tr v-for="a in alerts" :key="a.id">
              <td style="white-space:nowrap">{{ new Date(a.created_at).toLocaleString('ko-KR') }}</td>
              <td><span class="badge" :class="'sev-' + a.severity">{{ a.severity }}</span></td>
              <td>{{ a.message }}</td>
              <td><a v-if="safeUrl(a.document?.url)" :href="safeUrl(a.document.url)" target="_blank" rel="noopener noreferrer">열기</a></td>
              <td><button v-if="a.status === 'OPEN'" class="secondary" @click="ack(a.id)">확인</button></td>
            </tr>
            <tr v-if="!alerts.length"><td colspan="5" class="muted">알림이 없습니다.</td></tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="card section">
      <h2>알림 규칙 (핵심 키워드 → 관련 부서·임원 전송)</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>이름</th><th>Use Case</th><th>키워드</th><th>최소 영향도</th><th>부정만</th><th>심각도</th><th>채널</th><th></th></tr></thead>
          <tbody>
            <tr v-for="r in rules" :key="r.id">
              <td>{{ r.name }}</td><td>{{ r.use_case ? USE_CASES[r.use_case].no : '전체' }}</td>
              <td><span v-for="k in r.keywords" :key="k" class="tag">{{ k }}</span></td>
              <td>{{ r.min_impact }}</td><td>{{ r.negative_only ? '예' : '' }}</td>
              <td><span class="badge" :class="'sev-' + r.severity">{{ r.severity }}</span></td>
              <td>{{ r.channels.join(', ') }}</td>
              <td><button class="danger" @click="removeRule(r.id)">삭제</button></td>
            </tr>
          </tbody>
        </table>
      </div>
      <h3 style="color:var(--primary-dark)">규칙 추가</h3>
      <div class="row">
        <div><label>이름</label><input v-model="nr.name" /></div>
        <div><label>키워드(쉼표 구분)</label><input v-model="nr.keywords" placeholder="개정안, 과징금" /></div>
        <div><label>Use Case</label>
          <select v-model="nr.use_case"><option value="">전체</option>
            <option v-for="c in USE_CASE_ORDER" :key="c" :value="c">{{ USE_CASES[c].no }}. {{ USE_CASES[c].title }}</option></select>
        </div>
        <div><label>최소 영향도</label><input type="number" v-model.number="nr.min_impact" /></div>
        <div><label>심각도</label><select v-model="nr.severity"><option>LOW</option><option>MEDIUM</option><option>HIGH</option><option>CRITICAL</option></select></div>
        <div><label><input type="checkbox" v-model="nr.negative_only" style="width:auto" /> 부정 논조만</label></div>
        <button style="flex:0 0 auto" @click="addRule" :disabled="!nr.name">추가</button>
      </div>
    </div>
  </section>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { api, safeUrl } from '../api'
import { USE_CASE_ORDER, USE_CASES } from '../constants'

const alerts = ref([])
const rules = ref([])
const status = ref('OPEN')
const error = ref('')
const nr = reactive({ name: '', keywords: '', use_case: '', min_impact: 40, severity: 'HIGH', negative_only: false })

async function load() {
  try {
    alerts.value = (await api.alerts({ status: status.value, limit: 100 })).items
    rules.value = await api.rules()
    error.value = ''
  } catch (e) { error.value = e.message }
}
async function ack(id) { await api.ack(id); await load() }
async function removeRule(id) { if (confirm('규칙을 삭제할까요?')) { await api.deleteRule(id); await load() } }
async function addRule() {
  try {
    await api.createRule({ ...nr, use_case: nr.use_case || null, channels: ['ui', 'slack'],
      keywords: nr.keywords.split(',').map((s) => s.trim()).filter(Boolean) })
    nr.name = ''; nr.keywords = ''
    await load()
  } catch (e) { error.value = e.message }
}
onMounted(load)
</script>
