<template>
  <section>
    <!-- 영상의 작업 흐름을 화면으로 옮김: ① 요청서 작성 → ② 요소(선택자) 지정·검증 → ③ 계획(Plan) 검토 → ④ 승인·실행 → ⑤ CSV 확인 -->
    <div class="card section">
      <h2>① 수집 요청서 (자연어)</h2>
      <p class="muted">"이 페이지에서 이런 정보만 정리해 줘"라고 쓰면 AI 에이전트가 명세를 채우고, 선택자가 비어 있으면 HTML을 분석해 자동으로 찾아 줍니다.</p>
      <textarea v-model="request" rows="5" :placeholder="placeholder" />
      <div class="row" style="margin-top:8px">
        <button class="secondary" style="flex:0 0 auto" @click="request = placeholder">예시 요청서 넣기</button>
      </div>
    </div>

    <div class="card section">
      <h2>② 대상 · 요소 지정</h2>
      <div class="row">
        <div style="flex:3 1 320px"><label>대상 URL</label><input v-model="spec.url" placeholder="https://..." /></div>
        <div><label>Use Case</label>
          <select v-model="spec.use_case">
            <option v-for="c in USE_CASE_ORDER" :key="c" :value="c">{{ USE_CASES[c].no }}. {{ USE_CASES[c].title }}</option>
          </select>
        </div>
        <div><label>주제</label>
          <select v-model="spec.topic">
            <option v-for="(label, code) in TOPICS" :key="code" :value="code">{{ label }}</option>
          </select>
        </div>
        <div><label>렌더링</label>
          <select v-model="spec.render"><option value="browser">브라우저(동적, 더보기 클릭)</option><option value="static">정적 HTML(빠름)</option></select>
        </div>
      </div>
      <div class="row" style="margin-top:10px">
        <div><label>항목 컨테이너 선택자 (선택)</label><input v-model="spec.item_selector" placeholder="예: li.news_item" /></div>
      </div>
      <div class="table-wrap" style="margin-top:12px">
        <table>
          <thead><tr><th>컬럼명</th><th>CSS 선택자 (F12 → 요소 선택 → Copy selector)</th><th>추출 속성</th><th>매칭 수</th><th></th></tr></thead>
          <tbody>
            <tr v-for="(f, i) in spec.fields" :key="i">
              <td><input v-model="f.name" placeholder="title" /></td>
              <td><input v-model="f.selector" placeholder="비워두면 AI가 추론" /></td>
              <td><select v-model="f.attr"><option value="text">텍스트</option><option value="href">링크(href)</option><option value="src">이미지(src)</option><option value="html">HTML</option></select></td>
              <td>{{ counts[f.name] ?? '-' }}</td>
              <td><button class="secondary" @click="spec.fields.splice(i, 1)" :disabled="spec.fields.length === 1">삭제</button></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="row" style="margin-top:8px">
        <button class="secondary" style="flex:0 0 auto" @click="spec.fields.push({ name: '', selector: '', attr: 'text' })">+ 필드 추가</button>
        <button class="secondary" style="flex:0 0 auto" @click="validate" :disabled="busy || !canPreview || !canExec">선택자 검증(미리보기)</button>
      </div>

      <h3 style="margin-top:18px;color:var(--primary-dark)">③ 페이지 · 출력 옵션</h3>
      <div class="row">
        <div><label>페이지 이동 방식</label>
          <select v-model="spec.pagination.mode">
            <option value="none">단일 페이지</option><option value="more_button">더보기 버튼</option>
            <option value="next_link">다음 페이지 링크</option><option value="url_param">URL 페이지 파라미터</option>
          </select>
        </div>
        <div v-if="spec.pagination.mode === 'more_button'"><label>더보기 버튼 선택자</label><input v-model="spec.pagination.more_button_selector" placeholder="예: button.btn_more" /></div>
        <div v-if="spec.pagination.mode === 'next_link'"><label>다음 링크 선택자</label><input v-model="spec.pagination.next_link_selector" /></div>
        <div v-if="spec.pagination.mode === 'url_param'"><label>페이지 파라미터명</label><input v-model="spec.pagination.url_param" placeholder="page" /></div>
        <div><label>수집 페이지 수</label><input type="number" min="1" max="100" v-model.number="spec.pagination.max_pages" /></div>
      </div>
      <div class="row" style="margin-top:10px">
        <div><label><input type="checkbox" v-model="spec.headless" style="width:auto" /> 헤드리스 모드 (끄면 브라우저 창이 보임 — 로컬 실행 시)</label></div>
        <div><label><input type="checkbox" v-model="spec.include_timestamp" style="width:auto" /> 수집 시각(타임스탬프) 컬럼 포함</label></div>
        <div><label>출력 형식</label><select v-model="spec.output_format"><option value="csv">CSV</option><option value="json">JSON</option></select></div>
      </div>

      <div class="row" style="margin-top:16px">
        <button style="flex:0 0 auto" @click="makePlan" :disabled="busy || !canExec">{{ busy ? '처리 중…' : 'AI 계획 수립 (Plan 모드)' }}</button>
      </div>
      <div v-if="error" class="error">{{ error }}</div>
    </div>

    <div v-if="previewRows.length" class="card section">
      <h2>선택자 미리보기 ({{ previewTotal }}건, 첫 페이지 정적 HTML 기준)</h2>
      <PreviewTable :rows="previewRows" />
    </div>

    <div v-if="job" class="card section policy">
      <h2>④ 실행 계획 검토 <span class="badge" :class="'st-' + job.status">{{ STATUS_LABEL[job.status] }}</span></h2>
      <div v-if="job.plan?.error" class="error">{{ job.plan.error }}</div>
      <ol class="steps"><li v-for="s in job.plan?.steps || []" :key="s">{{ s }}</li></ol>
      <div v-for="w in job.plan?.warnings || []" :key="w" class="warn">⚠ {{ w }}</div>
      <div v-if="job.plan?.questions?.length">
        <strong>에이전트 확인 질문</strong>
        <ul><li v-for="q in job.plan.questions" :key="q">{{ q }}</li></ul>
      </div>
      <details v-if="job.plan?.notes?.length"><summary class="muted">에이전트 판단 근거</summary>
        <ul><li v-for="n in job.plan.notes" :key="n" class="muted">{{ n }}</li></ul>
      </details>
      <p class="muted">예상 수집량: 약 {{ job.plan?.estimated_items || 0 }}건 · 선택자 매칭: {{ job.plan?.selector_counts }}</p>
      <PreviewTable v-if="job.plan?.preview?.length" :rows="job.plan.preview" />
      <div class="row" style="margin-top:12px" v-if="['AWAITING_APPROVAL', 'SUCCEEDED', 'FAILED'].includes(job.status)">
        <button class="secondary" style="flex:0 0 auto" @click="applyPlanSpec">계획 명세를 폼에 반영</button>
        <button style="flex:0 0 auto" @click="approve" :disabled="busy || !canExec">승인 후 실행</button>
        <button class="secondary" style="flex:0 0 auto" @click="saveSource" :disabled="busy || !canExec">정기 수집으로 저장</button>
        <input v-model="cron" placeholder="cron (예: 0 */2 * * *)" style="flex:0 1 200px" />
      </div>
    </div>

    <div v-if="status" class="card section">
      <h2>⑤ 실행 상태 <span class="badge" :class="'st-' + status.status">{{ STATUS_LABEL[status.status] }}</span></h2>
      <div class="progress"><div :style="{ width: status.progress + '%' }" /></div>
      <p>수집 {{ status.item_count }}건 · 신규 {{ status.new_count }}건 · 알림 {{ status.alert_count }}건</p>
      <div v-if="status.error" class="error">{{ status.error }}</div>
      <div class="row" v-if="status.status === 'SUCCEEDED'">
        <a class="btn" style="flex:0 0 auto" :href="api.exportUrl(job.id)">결과 파일 다운로드</a>
        <RouterLink class="btn secondary" style="flex:0 0 auto" :to="{ path: '/documents', query: { job_id: job.id } }">분석 결과 보기</RouterLink>
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed, onUnmounted, reactive, ref } from 'vue'
import { api } from '../api'
import { STATUS_LABEL, TOPICS, USE_CASE_ORDER, USE_CASES } from '../constants'
import { session } from '../session'
import PreviewTable from '../components/PreviewTable.vue'

const placeholder = `https://sports.news.naver.com/wfootball/news/index 페이지에서 기사 제목과 원문 링크를 수집해줘.
CSV 파일로 정리해서 1열에는 기사의 제목, 2열에는 원문 링크가 오도록 해줘.
헤드리스 모드는 선택할 수 있게 하고, 더보기 버튼을 눌러 3페이지까지 수집해줘. 타임스탬프 포함.`

const request = ref('')
const spec = reactive({
  url: '', use_case: 'MEDIA', topic: 'GENERAL', render: 'browser', item_selector: '',
  fields: [{ name: 'title', selector: '', attr: 'text' }, { name: 'link', selector: '', attr: 'href' }],
  pagination: { mode: 'none', more_button_selector: '', next_link_selector: '', url_param: '', max_pages: 1, wait_ms: 1200 },
  headless: true, include_timestamp: true, output_format: 'csv',
})
const busy = ref(false)
const error = ref('')
const counts = ref({})
const previewRows = ref([])
const previewTotal = ref(0)
const job = ref(null)
const status = ref(null)
const cron = ref('')
let poll

const canExec = computed(() => !!session.user?.can_execute)
const canPreview = computed(() => spec.url && spec.fields.every((f) => f.name && f.selector))

function cleanSpec() {
  // 빈 값은 보내지 않아 자연어 요청서 해석값이 채워질 수 있게 한다
  const s = JSON.parse(JSON.stringify(spec))
  for (const k of ['url', 'item_selector']) if (!s[k]) delete s[k]
  for (const k of Object.keys(s.pagination)) if (s.pagination[k] === '') delete s.pagination[k]
  if (request.value && s.pagination.mode === 'none' && s.pagination.max_pages === 1) delete s.pagination.max_pages
  if (request.value && s.pagination.mode === 'none') delete s.pagination.mode
  s.fields = s.fields.filter((f) => f.name)
  return s
}

async function guard(fn) {
  busy.value = true; error.value = ''
  try { await fn() } catch (e) { error.value = e.message } finally { busy.value = false }
}

const validate = () => guard(async () => {
  const r = await api.preview(cleanSpec())
  counts.value = r.counts; previewRows.value = r.rows; previewTotal.value = r.total
})

const makePlan = () => guard(async () => {
  if (!request.value && !spec.url) throw new Error('요청서 또는 URL을 입력하세요')
  job.value = await api.plan(request.value || null, cleanSpec())
  status.value = null
  counts.value = job.value.plan?.selector_counts || {}
})

function applyPlanSpec() {
  const s = job.value.spec || {}
  Object.assign(spec, { ...s, item_selector: s.item_selector || '' })
  spec.fields = (s.fields || []).map((f) => ({ name: f.name, selector: f.selector, attr: f.attr || 'text' }))
  spec.pagination = { more_button_selector: '', next_link_selector: '', url_param: '', ...s.pagination }
}

const approve = () => guard(async () => {
  // 폼에서 수정한 값이 있으면 그 명세로 실행 (사람이 최종 결정)
  const formSpec = cleanSpec()
  const useForm = formSpec.url && formSpec.fields.every((f) => f.selector)
  job.value = await api.approve(job.value.id, useForm ? formSpec : null)
  startPolling()
})

const saveSource = () => guard(async () => {
  const s = job.value.spec
  await api.createSource({ name: `${USE_CASES[s.use_case || 'MEDIA'].title} - ${new URL(s.url).hostname}`,
    use_case: s.use_case || 'MEDIA', topic: spec.topic || s.topic || 'GENERAL', spec: s, schedule_cron: cron.value || null })
  alert('정기 수집 소스로 저장했습니다.')
})

function startPolling() {
  clearInterval(poll)
  poll = setInterval(async () => {
    try {
      status.value = await api.jobStatus(job.value.id)
      if (['SUCCEEDED', 'FAILED', 'CANCELLED'].includes(status.value.status)) {
        clearInterval(poll)
        job.value = await api.job(job.value.id)
      }
    } catch (e) { error.value = e.message; clearInterval(poll) }
  }, 1500)
}
onUnmounted(() => clearInterval(poll))
</script>
