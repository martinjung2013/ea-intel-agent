<template>
  <section>
    <div class="card section stakeholder">
      <h2>이해관계자 네트워크 (동시 언급 기반, {{ days }}일)</h2>
      <p class="muted">같은 기사에 함께 언급된 횟수로 관계를 추정합니다. 원 크기 = 영향력, 색 = 성향.</p>
      <svg :viewBox="`0 0 ${W} ${H}`" style="width:100%;max-height:420px;background:#fafafa;border-radius:8px" role="img" aria-label="이해관계자 네트워크">
        <line v-for="e in net.edges" :key="e.source + e.target" :x1="pos[e.source]?.x" :y1="pos[e.source]?.y"
              :x2="pos[e.target]?.x" :y2="pos[e.target]?.y" stroke="#94a3b8" :stroke-width="Math.min(1 + e.weight, 8)" />
        <g v-for="n in net.nodes" :key="n.id">
          <circle :cx="pos[n.id].x" :cy="pos[n.id].y" :r="8 + n.influence / 8" :fill="STANCE_COLOR[n.stance]" fill-opacity=".85" />
          <text :x="pos[n.id].x" :y="pos[n.id].y + 22 + n.influence / 8" text-anchor="middle" font-size="12" fill="#333">{{ n.id }}</text>
        </g>
      </svg>
      <p v-if="net.kol.length"><strong>핵심 오피니언 리더(KOL):</strong> <span v-for="k in net.kol" :key="k" class="tag">{{ k }}</span></p>
    </div>

    <div class="card section">
      <h2>이해관계자 목록</h2>
      <div class="table-wrap">
        <table>
          <thead><tr><th>이름</th><th>구분</th><th>소속</th><th>성향</th><th>영향력</th><th>관심 의제</th><th>언급</th><th>최근 언급</th></tr></thead>
          <tbody>
            <tr v-for="s in list" :key="s.id">
              <td>{{ s.name }}</td><td>{{ s.category }}</td><td>{{ s.organization }}</td>
              <td><span class="badge" :style="{ background: STANCE_COLOR[s.stance], color: '#fff' }">{{ STANCE_LABEL[s.stance] }}</span></td>
              <td>{{ s.influence }}</td><td><span v-for="i in s.interests" :key="i" class="tag">{{ i }}</span></td>
              <td>{{ s.mention_count }}</td><td>{{ s.last_mentioned_at ? new Date(s.last_mentioned_at).toLocaleDateString('ko-KR') : '-' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <h3 style="color:var(--primary-dark)">이해관계자 추가</h3>
      <div class="row">
        <div><label>이름/직함</label><input v-model="ns.name" /></div>
        <div><label>구분</label><select v-model="ns.category"><option>국회의원</option><option>정부</option><option>시민단체</option><option>학계</option><option>언론</option><option>기업</option></select></div>
        <div><label>소속</label><input v-model="ns.organization" /></div>
        <div><label>성향</label><select v-model="ns.stance"><option value="SUPPORT">우호</option><option value="NEUTRAL">중립</option><option value="OPPOSE">비우호</option></select></div>
        <div><label>영향력(0~100)</label><input type="number" v-model.number="ns.influence" /></div>
        <div><label>관심 의제(쉼표)</label><input v-model="ns.interests" /></div>
        <button style="flex:0 0 auto" :disabled="!ns.name" @click="add">추가</button>
      </div>
      <div v-if="error" class="error">{{ error }}</div>
    </div>
  </section>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { api } from '../api'

const STANCE_COLOR = { SUPPORT: '#10b981', NEUTRAL: '#9ca3af', OPPOSE: '#ef4444' }
const STANCE_LABEL = { SUPPORT: '우호', NEUTRAL: '중립', OPPOSE: '비우호' }
const W = 800, H = 400, days = 90
const list = ref([])
const net = ref({ nodes: [], edges: [], kol: [] })
const error = ref('')
const ns = reactive({ name: '', category: '국회의원', organization: '', stance: 'NEUTRAL', influence: 50, interests: '' })

// 원형 배치(의존성 없는 단순 레이아웃)
const pos = computed(() => {
  const n = net.value.nodes.length || 1
  return Object.fromEntries(net.value.nodes.map((d, i) => [d.id, {
    x: W / 2 + (W / 2 - 90) * Math.cos((2 * Math.PI * i) / n), y: H / 2 + (H / 2 - 60) * Math.sin((2 * Math.PI * i) / n),
  }]))
})
async function load() {
  try { list.value = await api.stakeholders(); net.value = await api.network(days); error.value = '' }
  catch (e) { error.value = e.message }
}
async function add() {
  try {
    await api.createStakeholder({ ...ns, interests: ns.interests.split(',').map((s) => s.trim()).filter(Boolean) })
    ns.name = ''; ns.interests = ''
    await load()
  } catch (e) { error.value = e.message }
}
onMounted(load)
</script>
