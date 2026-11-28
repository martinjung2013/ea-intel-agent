<template>
  <!-- 직접 그린 선 아이콘(외부 아이콘 세트·상표 이미지 없음). 흐름: name → 경로 목록 → 24px 격자 SVG -->
  <svg :width="size" :height="size" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"
       stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" class="icon">
    <path v-for="(d, i) in PATHS[name] || PATHS.dot" :key="i" :d="d" />
  </svg>
</template>

<script setup>
defineProps({ name: { type: String, default: 'dot' }, size: { type: [Number, String], default: 20 } })
// 각 아이콘은 SVG path 문자열 목록이다
const PATHS = {
  home: ['M3 11l9-7 9 7', 'M5 10v10h14V10', 'M10 20v-6h4v6'],
  rocket: ['M12 3c3 2 5 6 5 10l-2 3H9l-2-3c0-4 2-8 5-10z', 'M10 19l2 2 2-2', 'M12 10.5a1.5 1.5 0 1 0 0-.01'],
  database: ['M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3z', 'M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6', 'M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3'],
  gear: ['M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z', 'M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1'],
  chart: ['M4 20V4', 'M4 20h16', 'M8 16v-5M12 16V8M16 16v-8'],
  doc: ['M6 3h8l4 4v14H6z', 'M14 3v4h4', 'M9 12h6M9 16h6'],
  bolt: ['M13 2L4 14h7l-1 8 9-12h-7z'],
  bell: ['M6 16V11a6 6 0 0 1 12 0v5l2 2H4z', 'M10 20a2 2 0 0 0 4 0'],
  search: ['M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z', 'M20 20l-4-4'],
  chevron: ['M6 9l6 6 6-6'],
  menu: ['M4 6h16M4 12h16M4 18h16'],
  chat: ['M4 5h16v11H9l-5 4z'],
  shield: ['M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z', 'M9 12l2 2 4-4'],
  dot: ['M12 11a1 1 0 1 0 0 2 1 1 0 0 0 0-2z'],
}
</script>
