<template>
  <div>
    <div style="display:flex;height:10px;border-radius:5px;overflow:hidden;background:#e5e7eb" role="img"
         :aria-label="`긍정 ${pct.POSITIVE}% 중립 ${pct.NEUTRAL}% 부정 ${pct.NEGATIVE}%`">
      <div :style="{ width: pct.POSITIVE + '%', background: 'var(--pos)' }" />
      <div :style="{ width: pct.NEUTRAL + '%', background: 'var(--neu)' }" />
      <div :style="{ width: pct.NEGATIVE + '%', background: 'var(--neg)' }" />
    </div>
    <div class="muted" style="font-size:12px">
      긍정 {{ pct.POSITIVE }}% · 중립 {{ pct.NEUTRAL }}% · 부정 {{ pct.NEGATIVE }}%
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({ value: { type: Object, required: true } })
const pct = computed(() => {
  const v = props.value
  const total = (v.POSITIVE || 0) + (v.NEUTRAL || 0) + (v.NEGATIVE || 0)
  const p = (n) => (total ? Math.round(((n || 0) / total) * 100) : 0)
  return { POSITIVE: p(v.POSITIVE), NEUTRAL: p(v.NEUTRAL), NEGATIVE: p(v.NEGATIVE) }
})
</script>
