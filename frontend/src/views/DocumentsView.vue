<template>
  <section class="card">
    <h2>수집 문서 · AI 분석 결과</h2>
    <div class="row" style="margin-bottom:10px">
      <div><label>검색어</label><input v-model="f.q" @keyup.enter="load(0)" placeholder="제목·요약" /></div>
      <div><label>Use Case</label>
        <select v-model="f.use_case" @change="load(0)">
          <option value="">전체</option>
          <option v-for="c in USE_CASE_ORDER" :key="c" :value="c">{{ USE_CASES[c].no }}. {{ USE_CASES[c].title }}</option>
        </select>
      </div>
      <div><label>주제</label>
        <select v-model="f.topic" @change="load(0)">
          <option value="">전체</option>
          <option v-for="(label, code) in TOPICS" :key="code" :value="code">{{ label }}</option>
        </select>
      </div>
      <div><label>감성</label>
        <select v-model="f.sentiment" @change="load(0)">
          <option value="">전체</option><option value="POSITIVE">긍정</option><option value="NEUTRAL">중립</option><option value="NEGATIVE">부정</option>
        </select>
      </div>
      <div><label>최소 영향도</label><input type="number" min="0" max="100" v-model.number="f.min_impact" @change="load(0)" /></div>
      <a class="btn secondary" style="flex:0 0 auto" :href="api.documentsCsvUrl(f)">CSV 내보내기</a>
    </div>
    <p class="muted">총 {{ total }}건 <span v-if="f.job_id">· 작업 {{ f.job_id }} <a href="#" @click.prevent="f.job_id = ''; load(0)">필터 해제</a></span></p>
    <div v-if="error" class="error">{{ error }}</div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>수집일시</th><th>UC</th><th>주제</th><th>제목</th><th>감성</th><th>영향도</th><th>키워드</th><th>이해관계자</th></tr></thead>
        <tbody>
          <tr v-for="d in items" :key="d.id">
            <td style="white-space:nowrap">{{ new Date(d.collected_at).toLocaleString('ko-KR') }}</td>
            <td>{{ USE_CASES[d.use_case]?.no }}</td>
            <td><span v-if="d.topic && d.topic !== 'GENERAL'" class="tag" :class="'topic-' + d.topic">{{ TOPICS[d.topic] }}</span></td>
            <td><a v-if="safeUrl(d.url)" :href="safeUrl(d.url)" target="_blank" rel="noopener noreferrer">{{ d.title }}</a><span v-else>{{ d.title }}</span>
              <div class="muted" v-if="d.summary && d.summary !== d.title">{{ d.summary }}</div></td>
            <td><span class="badge" :class="'s-' + d.sentiment">{{ SENTIMENT_LABEL[d.sentiment] }}</span></td>
            <td><strong>{{ d.impact_score }}</strong></td>
            <td><span v-for="k in d.keywords" :key="k" class="tag">{{ k }}</span></td>
            <td>{{ d.stakeholders.join(', ') }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="row" style="margin-top:10px">
      <button class="secondary" style="flex:0 0 auto" :disabled="offset === 0" @click="load(offset - limit)">이전</button>
      <button class="secondary" style="flex:0 0 auto" :disabled="offset + limit >= total" @click="load(offset + limit)">다음</button>
    </div>
  </section>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api, safeUrl } from '../api'
import { SENTIMENT_LABEL, TOPICS, USE_CASE_ORDER, USE_CASES } from '../constants'

const route = useRoute()
const f = reactive({ q: route.query.q || '', use_case: route.query.use_case || '', sentiment: '', min_impact: 0, job_id: route.query.job_id || '', topic: route.query.topic || '' })
const items = ref([])
const total = ref(0)
const offset = ref(0)
const limit = 50
const error = ref('')
async function load(off = 0) {
  try {
    const r = await api.documents({ ...f, limit, offset: off })
    items.value = r.items; total.value = r.total; offset.value = off; error.value = ''
  } catch (e) { error.value = e.message }
}
onMounted(() => load(0))
</script>
