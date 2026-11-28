<template>
  <!-- 히어로 배너: 남색 바탕 + 직접 그린 선 무늬(SVG, 외부 이미지 없음) 위에 제목·설명 -->
  <section class="hero-banner">
    <svg class="hero-art" viewBox="0 0 800 160" preserveAspectRatio="none" aria-hidden="true">
      <g stroke="rgba(255,255,255,.16)" stroke-width="1.2" fill="none">
        <path v-for="i in 14" :key="i" :d="`M${380 + i * 6},170 L${560 + i * 22},-10`" />
        <path v-for="i in 8" :key="'b' + i" :d="`M${420 - i * 10},170 L${300 + i * 40},-10`" />
      </g>
    </svg>
    <div class="hero-text">
      <h1>{{ title }}</h1>
      <p>{{ subtitle }}</p>
    </div>
  </section>
</template>

<script setup>
defineProps({ title: { type: String, required: true }, subtitle: { type: String, default: '' } })
</script>
