<template>
  <section>
    <div class="card section stakeholder">
      <h2>부동산 하이브리드 RAG 질의</h2>
      <p class="muted">실시간 수집·품질 검증을 통과한 문서만 검색합니다(벡터 + 키워드 하이브리드). 답변의 모든 문장·수치는 근거 문서로 검증하며, 근거가 없으면 답하지 않습니다.</p>
      <form class="row" @submit.prevent="ask">
        <div style="flex:4 1 360px"><label>질문</label><input v-model="question" placeholder="예: 강남구 재건축 아파트 매매가는? / 주담대 스트레스 금리는?" /></div>
        <div style="flex:1 1 120px"><label>지역(선택)</label>
          <select v-model="region"><option value="">전체</option><option v-for="r in REGIONS" :key="r">{{ r }}</option></select>
        </div>
        <button style="flex:0 0 auto" :disabled="busy || question.length < 2">{{ busy ? '검색 중…' : '질의' }}</button>
      </form>
      <div v-if="error" class="error">{{ error }}</div>
    </div>

    <div v-if="res" class="card section answer-card" :class="res.abstained ? '' : res.grounded ? 'policy' : 'risk'">
      <h2>답변
        <span class="badge" :class="status(res).cls">{{ status(res).label }}</span>
        <span v-if="res.official_used" class="tag topic-REAL_ESTATE">공식 실거래가 근거</span>
        <span class="muted" style="font-size:13px"> · 신뢰도 {{ Math.round(res.confidence * 100) }}% · 시도 {{ res.attempts }}회 · {{ res.latency_ms }}ms · 설정 v{{ res.config_version }}</span>
      </h2>
      <p style="white-space:pre-wrap;font-size:16px">{{ res.answer }}</p>
      <div v-if="res.unsupported?.length" class="warn">근거로 확인되지 않아 제외된 문장: {{ res.unsupported.join(' / ') }}</div>
      <h3 style="color:var(--primary-dark)">근거 문서</h3>
      <ol>
        <li v-for="c in res.citations" :key="c.n" :style="c.document_id?.startsWith('official:') ? 'font-weight:bold' : ''">
          <a v-if="safeUrl(c.url)" :href="safeUrl(c.url)" target="_blank" rel="noopener noreferrer">{{ c.title }}</a><span v-else>{{ c.title }}</span>
          <span class="muted"> · 수집 {{ (c.collected_at || '').slice(0, 10) }} · 품질 {{ c.quality?.toFixed(2) }}</span>
          <div class="muted">{{ c.snippet }}</div>
        </li>
      </ol>
      <div class="row" style="margin-top:10px">
        <button class="secondary" style="flex:0 0 auto" @click="fb(1)" :disabled="fbDone">정확함 👍</button>
        <input v-model="correction" placeholder="틀렸다면 올바른 답을 적어 주세요(평가셋에 편입되어 재귀 개선에 사용)" style="flex:3 1 300px" />
        <button class="danger" style="flex:0 0 auto" @click="fb(-1)" :disabled="fbDone || !correction">틀림 👎</button>
      </div>
      <p v-if="fbDone" class="muted">피드백이 반영되었습니다{{ fbEval ? ' — 평가셋에 추가됨' : '' }}.</p>
    </div>

    <div class="card section">
      <h2>최근 질의</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>시각</th><th>질문</th><th>근거</th><th>신뢰도</th><th>피드백</th><th>사용자</th></tr></thead>
          <tbody>
            <tr v-for="q in history" :key="q.id">
              <td style="white-space:nowrap">{{ new Date(q.created_at).toLocaleString('ko-KR') }}</td>
              <td>{{ q.question }}</td>
              <td><span class="badge" :class="status(q).cls">{{ status(q).short }}</span></td>
              <td>{{ Math.round(q.confidence * 100) }}%</td>
              <td>{{ q.feedback === 1 ? '👍' : q.feedback === -1 ? '👎' : '' }}</td>
              <td>{{ q.asked_by }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { api, safeUrl } from '../api'

const REGIONS = ['서울', '경기', '인천', '부산', '대구', '광주', '대전', '울산', '세종', '강원', '충북', '충남', '전북', '전남', '경북', '경남', '제주']
const question = ref('')
const region = ref('')
const res = ref(null)
const busy = ref(false)
const error = ref('')
const correction = ref('')
const fbDone = ref(false)
const fbEval = ref(false)
const history = ref([])
// 답변 보류(근거 없음)는 환각이 아니므로 근거 검증상 '통과'지만, 사용자에게는 '보류'로 구분해 보여 준다
function status(r) {
  const abstained = r.abstained ?? (r.answer || '').includes('확인되지 않습니다')
  if (abstained) return { label: '답변 보류(근거 없음)', short: '보류', cls: 's-NEUTRAL' }
  return r.grounded ? { label: '근거 검증 통과', short: '통과', cls: 's-POSITIVE' }
    : { label: '근거 부족', short: '부족', cls: 's-NEGATIVE' }
}

async function loadHistory() { try { history.value = await api.ragQueries() } catch { /* noop */ } }
async function ask() {
  busy.value = true; error.value = ''; fbDone.value = false; correction.value = ''
  try { res.value = await api.ask(question.value, region.value); await loadHistory() }
  catch (e) { error.value = e.message } finally { busy.value = false }
}
async function fb(rating) {
  try {
    const r = await api.feedback(res.value.query_id, rating, rating < 0 ? correction.value : null)
    fbDone.value = true; fbEval.value = r.eval_item_created; await loadHistory()
  } catch (e) { error.value = e.message }
}
onMounted(loadHistory)
</script>
