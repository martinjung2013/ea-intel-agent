<template>
  <!-- 왼쪽 사이드 메뉴. 흐름: NAV → 그룹(현재 경로가 속하면 펼침) → 제목 클릭으로 접기·펼치기 → 항목 링크(현재 경로 강조) -->
  <nav class="side-nav" aria-label="주 메뉴">
    <template v-for="g in NAV" :key="g.key">
      <RouterLink v-if="!g.items" :to="g.to" class="nav-item top" :class="{ active: current === g.to }">
        <Icon :name="g.icon" :size="18" /> {{ g.label }}
      </RouterLink>
      <div v-else class="nav-group">
        <button type="button" class="nav-item top" data-test="nav-group" :aria-expanded="String(!!open[g.key])"
                @click="open[g.key] = !open[g.key]">
          <Icon :name="g.icon" :size="18" /> <span class="grow">{{ g.label }}</span>
          <Icon name="chevron" :size="16" class="chev" :class="{ up: open[g.key] }" />
        </button>
        <div v-show="open[g.key]" class="nav-sub">
          <RouterLink v-for="i in g.items" :key="i.to" :to="i.to" class="nav-item" :class="{ active: current === i.to }">
            {{ i.label }}
          </RouterLink>
        </div>
      </div>
    </template>
  </nav>
</template>

<script setup>
import { reactive, watch } from 'vue'
import Icon from './Icon.vue'
import { NAV, groupOf } from '../nav'

const props = defineProps({ current: { type: String, default: '/' } })
// 그룹별 펼침 상태. 현재 경로가 속한 그룹은 펼친다(다른 그룹 상태는 사용자가 정한 대로 둔다)
const open = reactive({})
watch(() => props.current, (p) => { const k = groupOf(p); if (k) open[k] = true }, { immediate: true })
</script>
