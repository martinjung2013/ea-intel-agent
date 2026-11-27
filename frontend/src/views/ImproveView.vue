<template>
  <section>
    <div class="card section">
      <h2>정확성 평가 · 재귀 개선</h2>
      <p class="muted">① 데이터 생성(평가셋) → ② 평가(hit@k·MRR·정답률·근거율) → ③ 재귀 개선(설정 탐색·반복, 개선폭이 기준 미만이면 수렴) → ④ 관리자 승인 후 운영 반영</p>
      <div class="row">
        <button class="secondary" style="flex:0 0 auto" @click="gen" :disabled="busy">① 평가셋 생성(30)</button>
        <button class="secondary" style="flex:0 0 auto" @click="run" :disabled="busy">② 현재 설정 평가</button>
        <button style="flex:0 0 auto" @click="improve" :disabled="busy || running">③ 재귀 개선 실행</button>
      </div>
      <div v-if="msg" class="warn">{{ msg }}</div>
      <div v-if="error" class="error">{{ error }}</div>
      <div v-if="evalRes" class="kpis" style="margin-top:12px">
        <div class="kpi" v-for="k in METRICS" :key="k"><div class="v">{{ (evalRes.metrics[k] * 100).toFixed(1) }}%</div><div class="l">{{ LABEL[k] }}</div></div>
      </div>
    </div>

    <div class="card section policy">
      <h2>개선 실행 이력</h2>
      <div v-for="r in runs" :key="r.id" style="border-bottom:1px solid var(--line);padding:10px 0">
        <div><span class="badge" :class="r.status === 'DONE' ? 'st-SUCCEEDED' : r.status === 'FAILED' ? 'st-FAILED' : 'st-RUNNING'">{{ r.status }}</span>
          <span class="muted"> {{ new Date(r.created_at).toLocaleString('ko-KR') }} · {{ r.requested_by }}</span></div>
        <div v-if="r.status === 'DONE'">
          정확도 {{ pctx(r.baseline.accuracy) }} → <strong>{{ pctx(r.best.accuracy) }}</strong>
          (반복 {{ r.iterations.length }}회: <span v-for="it in r.iterations" :key="it.iteration" class="tag">#{{ it.iteration }} +{{ (it.gain * 100).toFixed(1) }}p</span>)
          <span v-if="r.best_config_id" class="tag topic-REAL_ESTATE">후보 설정 생성</span>
          <ul><li v-for="x in r.recommendations" :key="x" class="muted">{{ x }}</li></ul>
        </div>
        <div v-if="r.error" class="error">{{ r.error }}</div>
      </div>
      <p v-if="!runs.length" class="muted">실행 이력이 없습니다.</p>
    </div>

    <div class="card section">
      <h2>RAG 설정 버전</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>버전</th><th>상태</th><th>α(벡터)</th><th>RRF k</th><th>후보</th><th>최신성</th><th>품질</th><th>정확도</th><th>생성</th><th></th></tr></thead>
          <tbody>
            <tr v-for="c in configs" :key="c.id">
              <td>v{{ c.version }}</td>
              <td><span class="badge" :class="c.status === 'ACTIVE' ? 'st-SUCCEEDED' : c.status === 'CANDIDATE' ? 'st-AWAITING_APPROVAL' : 'st-CANCELLED'">{{ c.status }}</span></td>
              <td>{{ c.params.alpha }}</td><td>{{ c.params.rrf_k }}</td><td>{{ c.params.candidate_k }}</td>
              <td>{{ c.params.freshness_weight }}</td><td>{{ c.params.quality_weight }}</td>
              <td>{{ c.metrics?.accuracy != null ? pctx(c.metrics.accuracy) : '-' }}</td>
              <td class="muted">{{ c.created_by }}</td>
              <td><button v-if="c.status === 'CANDIDATE'" :disabled="session.user?.role !== 'admin'" @click="promote(c.id)">운영 반영(관리자)</button></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api } from '../api'
import { session } from '../session'

const METRICS = ['accuracy', 'hit_at_k', 'mrr', 'answer_acc', 'grounded_rate']
const LABEL = { accuracy: '정확도(주 지표)', hit_at_k: '검색 적중률 hit@k', mrr: 'MRR', answer_acc: '정답 포함률', grounded_rate: '근거 검증 통과율' }
const pctx = (v) => `${((v || 0) * 100).toFixed(1)}%`
const busy = ref(false)
const msg = ref('')
const error = ref('')
const evalRes = ref(null)
const runs = ref([])
const configs = ref([])
const running = computed(() => runs.value.some((r) => r.status === 'RUNNING'))
let timer

async function load(background = false) {
  try {
    runs.value = await api.improveRuns(background ? { background: true } : undefined)
    if (!background) configs.value = await api.ragConfigs()
  } catch (e) { error.value = e.message }
}
async function act(fn, done) {
  busy.value = true; error.value = ''; msg.value = ''
  try { const r = await fn(); done?.(r); await load() } catch (e) { error.value = e.message } finally { busy.value = false }
}
const gen = () => act(() => api.evalGenerate(30), (r) => { msg.value = `평가셋 ${r.created}건 생성(${r.method})` })
const run = () => act(() => api.evalRun(), (r) => { evalRes.value = r; msg.value = `평가 ${r.metrics.n}건, 실패 ${r.failures.length}건` })
const improve = () => act(() => api.improveRun(), () => { msg.value = '재귀 개선을 시작했습니다(워커 실행)' })
const promote = (id) => act(() => api.promote(id), () => { msg.value = '운영 설정으로 반영했습니다' })
onMounted(() => { load(); timer = setInterval(async () => { if (running.value) { await load(true); if (!running.value) configs.value = await api.ragConfigs() } }, 3000) })
onUnmounted(() => clearInterval(timer))
</script>
