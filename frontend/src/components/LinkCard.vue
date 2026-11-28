<template>
  <!-- 링크 카드: 아이콘·제목 → 설명 → 링크 목록(파란 굵은 글씨) → 선택적으로 슬롯 내용 -->
  <section class="link-card">
    <header><span class="lc-icon"><Icon :name="icon" :size="26" /></span><h2>{{ title }}</h2></header>
    <p v-if="desc" class="lc-desc">{{ desc }}</p>
    <ul v-if="links.length" class="lc-links">
      <li v-for="l in links" :key="l.to + l.label"><RouterLink :to="l.to">{{ l.label }}</RouterLink></li>
    </ul>
    <slot />
  </section>
</template>

<script setup>
import Icon from './Icon.vue'

defineProps({
  icon: { type: String, default: 'doc' },
  title: { type: String, required: true },
  desc: { type: String, default: '' },
  links: { type: Array, default: () => [] },
})
</script>
