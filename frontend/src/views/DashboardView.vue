<template>
  <section>
    <div class="kpis" v-if="data">
      <div class="kpi"><div class="v">{{ data.kpi.total_documents }}</div><div class="l">누적 수집 문서</div></div>
      <div class="kpi"><div class="v">{{ data.kpi.today_documents }}</div><div class="l">오늘 수집</div></div>
      <div class="kpi"><div class="v" style="color:var(--risk)">{{ data.kpi.open_alerts }}</div><div class="l">미확인 알림</div></div>
      <div class="kpi"><div class="v">{{ data.kpi.running_jobs }}</div><div class="l">실행 중 작업</div></div>
      <div class="kpi"><div class="v">{{ data.kpi.awaiting_approval }}</div><div class="l">승인 대기</div></div>
      <div class="kpi"><div class="v">{{ Math.round(data.kpi.negative_ratio * 100) }}%</div><div class="l">부정 여론 비율({{ days }}일)</div></div>
    </div>
    <div v-if="error" class="error">대시보드를 불러오지 못했습니다: {{ error }}</div>

    <div class="container">
      <UseCaseCard v-for="code in USE_CASE_ORDER" :key="code" :code="code" :stats="data?.use_cases?.[code]" />
    </div>

    <div class="topic-strip" v-if="data?.topics">
      <template v-for="(t, code) in data.topics" :key="code">
        <div v-if="code !== 'GENERAL'" class="topic-chip">
          <div class="muted">주제 · {{ t.label }}</div>
          <div class="v">{{ t.count }}건</div>
          <div class="muted">부정 {{ t.negative }}건 · 평균 영향도 {{ t.avg_impact }}</div>
          <RouterLink :to="{ path: '/documents', query: { topic: code } }" class="muted">문서 보기 →</RouterLink>
        </div>
      </template>
    </div>

    <div class="card section" style="margin-top:25px" v-if="data && data.trend.length">
      <h2>일자별 여론 추이 ({{ days }}일)</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>일자</th><th>긍정</th><th>중립</th><th>부정</th><th style="width:40%">분포</th></tr></thead>
          <tbody>
            <tr v-for="t in data.trend" :key="t.date">
              <td>{{ t.date }}</td><td>{{ t.POSITIVE }}</td><td>{{ t.NEUTRAL }}</td><td>{{ t.NEGATIVE }}</td>
              <td><SentimentBar :value="t" /></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>
</template>

<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { api } from '../api'
import { USE_CASE_ORDER } from '../constants'
import SentimentBar from '../components/SentimentBar.vue'
import UseCaseCard from '../components/UseCaseCard.vue'

const days = 14
const data = ref(null)
const error = ref('')
let timer
async function load(background = false) {
  try { data.value = await api.dashboard(days, { background }); error.value = '' } catch (e) { error.value = e.message }
}
// 자동 갱신은 백그라운드 요청 → 세션 유휴 시간을 연장하지 않음
onMounted(() => { load(); timer = setInterval(() => load(true), 30000) })
onUnmounted(() => clearInterval(timer))
</script>
