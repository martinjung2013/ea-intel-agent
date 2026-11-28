<template>
  <!-- 홈. 흐름: 히어로 → 링크 카드 2열(시작하기·최근 알림·무엇을 하시겠어요·주요 지표) → Use Case 카드 → 주제·여론 추이 -->
  <section>
    <HeroBanner title="인텔리전스 콘솔"
                subtitle="부동산 하이브리드 RAG와 대외협력 수집을 한 곳에서 — 질의하고, 수집하고, 품질과 개선 상태를 확인하세요." />
    <div v-if="error" class="error">대시보드를 불러오지 못했습니다: {{ error }}</div>

    <div class="grid-2">
      <LinkCard icon="rocket" title="시작하기" desc="근거가 있을 때만 답하는 RAG 질의부터 시작하세요."
                :links="[{ to: '/rag', label: '부동산 RAG 질의' }, { to: '/studio', label: '크롤링 스튜디오에서 수집 계획 만들기' },
                         { to: '/documents', label: '수집 문서 찾아보기' }, { to: '/quality', label: '데이터 품질 확인' }]" />
      <LinkCard icon="bell" title="최근 알림" desc="확인하지 않은 알림입니다.">
        <ul class="lc-links" v-if="alerts.length">
          <li v-for="a in alerts" :key="a.id">
            <RouterLink to="/alerts">{{ (a.message || "").slice(0, 60) }}</RouterLink>
            <span class="badge" :class="`sev-${a.severity}`" style="margin-left:6px">{{ a.severity }}</span>
          </li>
        </ul>
        <p v-else class="muted">미확인 알림이 없습니다.</p>
      </LinkCard>
      <LinkCard icon="doc" title="무엇을 하시겠어요?"
                :links="[{ to: '/jobs', label: '수집 작업 승인·진행 확인' }, { to: '/sources', label: '정기 수집 등록' },
                         { to: '/improve', label: '평가셋으로 재귀 개선 실행' }, { to: '/stakeholders', label: '이해관계자 네트워크 보기' },
                         { to: '/alerts', label: '알림 규칙 관리' }]" />
      <LinkCard icon="chart" :title="`주요 지표 (${days}일)`">
        <div class="kpis" v-if="data" style="margin:12px 0 0">
          <div class="kpi"><div class="v">{{ data.kpi.total_documents }}</div><div class="l">누적 수집 문서</div></div>
          <div class="kpi"><div class="v">{{ data.kpi.today_documents }}</div><div class="l">오늘 수집</div></div>
          <div class="kpi"><div class="v" style="color:var(--danger)">{{ data.kpi.open_alerts }}</div><div class="l">미확인 알림</div></div>
          <div class="kpi"><div class="v">{{ data.kpi.running_jobs }}</div><div class="l">실행 중 작업</div></div>
          <div class="kpi"><div class="v">{{ data.kpi.awaiting_approval }}</div><div class="l">승인 대기</div></div>
          <div class="kpi"><div class="v">{{ Math.round(data.kpi.negative_ratio * 100) }}%</div><div class="l">부정 여론 비율</div></div>
        </div>
        <p v-else class="muted">지표를 불러오는 중…</p>
      </LinkCard>
    </div>

    <h2 class="page-title" style="margin-top:26px">Use Case</h2>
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

    <div class="card section" style="margin-top:18px" v-if="data && data.trend.length">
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
import HeroBanner from '../components/HeroBanner.vue'
import LinkCard from '../components/LinkCard.vue'
import SentimentBar from '../components/SentimentBar.vue'
import UseCaseCard from '../components/UseCaseCard.vue'

const days = 14
const data = ref(null)
const alerts = ref([])
const error = ref('')
let timer
// 지표·최근 알림 불러오기. 자동 갱신은 백그라운드 요청이라 세션 유휴 시간을 연장하지 않는다
async function load(background = false) {
  try { data.value = await api.dashboard(days, { background }); error.value = '' } catch (e) { error.value = e.message }
  try { alerts.value = ((await api.alerts({ status: 'OPEN', limit: 5 }))?.items || []).slice(0, 5) } catch { alerts.value = [] }
}
onMounted(() => { load(); timer = setInterval(() => load(true), 30000) })
onUnmounted(() => clearInterval(timer))
</script>
