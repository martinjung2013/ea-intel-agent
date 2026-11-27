<template>
  <div class="card" :class="uc.cls" :data-uc="code">
    <!-- 원본 HTML 카드 구조(제목·개요·태그 3개)를 그대로 유지하고, 하단에 실시간 지표를 덧붙인다 -->
    <h2>{{ uc.no }}. {{ uc.title }}</h2>
    <p><strong>개요:</strong> {{ uc.overview }}</p>
    <ul>
      <li v-for="[tag, text] in uc.items" :key="tag"><span class="tag">{{ tag }}</span> {{ text }}</li>
    </ul>
    <template v-if="stats">
      <hr style="border:0;border-top:1px solid var(--line)" />
      <div class="row" style="align-items:center">
        <div><strong style="font-size:22px">{{ stats.count }}</strong> <span class="muted">건 수집</span></div>
        <div><span class="muted">평균 영향도</span> <strong>{{ stats.avg_impact }}</strong></div>
      </div>
      <SentimentBar :value="stats.sentiment" style="margin:8px 0" />
      <div v-if="stats.top_keywords.length" style="margin-bottom:6px">
        <span v-for="k in stats.top_keywords" :key="k" class="tag">#{{ k }}</span>
      </div>
      <ul v-if="stats.latest.length" style="font-size:14px">
        <li v-for="d in stats.latest.slice(0, 3)" :key="d.id">
          <span class="badge" :class="'s-' + d.sentiment">{{ SENTIMENT_LABEL[d.sentiment] }}</span>
          <a v-if="safeUrl(d.url)" :href="safeUrl(d.url)" target="_blank" rel="noopener noreferrer">{{ d.title }}</a>
          <span v-else>{{ d.title }}</span>
          <span class="muted"> · 영향도 {{ d.impact_score }}</span>
        </li>
      </ul>
      <p v-else class="muted">최근 수집 문서가 없습니다.</p>
      <RouterLink :to="{ path: '/documents', query: { use_case: code } }" class="muted">전체 보기 →</RouterLink>
    </template>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { safeUrl } from '../api'
import { SENTIMENT_LABEL, USE_CASES } from '../constants'
import SentimentBar from './SentimentBar.vue'

const props = defineProps({ code: { type: String, required: true }, stats: { type: Object, default: null } })
const uc = computed(() => USE_CASES[props.code])
</script>
