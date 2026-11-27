<template>
  <section>
    <div class="kpis" v-if="s">
      <div class="kpi"><div class="v">{{ Math.round(s.pass_rate * 100) }}%</div><div class="l">품질 게이트 통과율</div></div>
      <div class="kpi"><div class="v">{{ s.avg_score }}</div><div class="l">평균 품질 점수</div></div>
      <div class="kpi"><div class="v" style="color:var(--risk)">{{ s.status.QUARANTINED || 0 }}</div><div class="l">격리 문서</div></div>
      <div class="kpi"><div class="v">{{ s.chunks }}</div><div class="l">색인 청크({{ s.vector_backend }})</div></div>
      <div class="kpi"><div class="v">{{ Math.round(s.answers.grounded_rate * 100) }}%</div><div class="l">답변 근거 통과율({{ s.answers.total }}건)</div></div>
      <div class="kpi"><div class="v">{{ s.answers.negative_feedback }}</div><div class="l">오답 피드백</div></div>
    </div>
    <div v-if="error" class="error">{{ error }}</div>

    <div class="container" v-if="s">
      <div class="card policy">
        <h2>품질 점수 분포</h2>
        <div v-for="h in s.histogram" :key="h.bucket" style="display:flex;align-items:center;gap:8px;font-size:13px">
          <span style="width:64px">{{ h.bucket }}</span>
          <div style="flex:1;background:#e5e7eb;height:12px;border-radius:4px">
            <div :style="{ width: pct(h.count) + '%', background: 'var(--policy)', height: '12px', borderRadius: '4px' }" />
          </div>
          <span style="width:32px;text-align:right">{{ h.count }}</span>
        </div>
        <p class="muted">6개 차원: 완전성·유효성·유일성(근사 중복)·일관성(수치 이상치)·적시성·신뢰성(출처 등급). 완전성·유효성·유일성은 필수 조건.</p>
      </div>
      <div class="card risk">
        <h2>주요 품질 결함</h2>
        <ul><li v-for="f in s.top_flags" :key="f.flag"><span class="tag">{{ f.count }}</span> {{ f.flag }}</li></ul>
        <p v-if="!s.top_flags.length" class="muted">결함이 없습니다.</p>
        <button class="secondary" @click="reindex" :disabled="busy">전체 재평가·재색인</button>
      </div>
    </div>

    <div class="card section stakeholder" style="margin-top:25px" v-if="off">
      <h2>공식 수치 원천 — 국토교통부 아파트 매매 실거래가</h2>
      <p class="muted">가격 질문은 기사 문장 대신 이 공식 통계(해제 거래 제외)를 1순위 근거로 답합니다. 기사 수치가 공식 범위를 벗어나면 답변에 표시합니다.</p>
      <div v-if="!off.key_configured" class="warn">공공데이터포털 인증키(DATA_GO_KR_SERVICE_KEY)가 설정되지 않아 동기화할 수 없습니다.</div>
      <div class="table-wrap" v-if="off.districts.length">
        <table>
          <thead><tr><th>지역</th><th>거래 건수</th><th>최근 계약일</th><th>동기화 시각</th></tr></thead>
          <tbody><tr v-for="d in off.districts" :key="d.lawd_cd"><td>{{ d.district }}</td><td>{{ d.trades }}</td><td>{{ d.latest_deal }}</td>
            <td class="muted">{{ d.fetched_at ? new Date(d.fetched_at).toLocaleString('ko-KR') : '-' }}</td></tr></tbody>
        </table>
      </div>
      <div class="row" style="margin-top:10px">
        <select v-model="syncDistrict" style="flex:0 1 220px"><option value="">설정된 전체 지역</option>
          <option v-for="d in off.supported_districts" :key="d">{{ d }}</option></select>
        <button style="flex:0 0 auto" :disabled="busy || !off.key_configured" @click="syncOfficial">최근 3개월 동기화</button>
      </div>
    </div>

    <div class="card section" style="margin-top:25px">
      <h2>격리 문서 검토 (사람 확인 후 해제)</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>제목</th><th>점수</th><th>사유</th><th>추출 사실</th><th></th></tr></thead>
          <tbody>
            <tr v-for="d in docs" :key="d.id">
              <td><a v-if="safeUrl(d.url)" :href="safeUrl(d.url)" target="_blank" rel="noopener noreferrer">{{ d.title }}</a><span v-else>{{ d.title }}</span></td>
              <td>{{ d.quality_score }}</td>
              <td><span v-for="f in d.quality_flags" :key="f" class="tag">{{ f }}</span></td>
              <td class="muted">{{ factText(d.facts) }}</td>
              <td><button class="secondary" @click="release(d.id)" :disabled="busy">해제·색인</button></td>
            </tr>
            <tr v-if="!docs.length"><td colspan="5" class="muted">격리 문서가 없습니다.</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { api, safeUrl } from '../api'

const s = ref(null)
const off = ref(null)
const syncDistrict = ref('')
const docs = ref([])
const error = ref('')
const busy = ref(false)
const pct = (n) => { const m = Math.max(...s.value.histogram.map((h) => h.count), 1); return Math.round((n / m) * 100) }
const factText = (f) => [...(f?.regions || []), ...(f?.districts || []), ...(f?.deal_types || [])].join(' ')
async function load() {
  try {
    s.value = await api.qualitySummary(); docs.value = await api.qualityDocs('QUARANTINED')
    off.value = await api.officialSummary(); error.value = ''
  }
  catch (e) { error.value = e.message }
}
async function release(id) { busy.value = true; try { await api.release(id); await load() } catch (e) { error.value = e.message } finally { busy.value = false } }
async function syncOfficial() {
  busy.value = true
  try { await api.officialSync(syncDistrict.value ? [syncDistrict.value] : null, null); setTimeout(load, 5000) }
  catch (e) { error.value = e.message } finally { busy.value = false }
}
async function reindex() { busy.value = true; try { await api.reindex(); await load() } catch (e) { error.value = e.message } finally { busy.value = false } }
onMounted(load)
</script>
