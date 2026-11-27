<template>
  <div class="table-wrap">
    <table>
      <thead><tr><th>#</th><th v-for="c in cols" :key="c">{{ c }}</th></tr></thead>
      <tbody>
        <tr v-for="(r, i) in rows" :key="i">
          <td>{{ i + 1 }}</td>
          <td v-for="c in cols" :key="c">
            <a v-if="safeUrl(r[c])" :href="safeUrl(r[c])" target="_blank" rel="noopener noreferrer">{{ r[c] }}</a>
            <span v-else>{{ r[c] }}</span>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { safeUrl } from '../api'

const props = defineProps({ rows: { type: Array, required: true } })
const cols = computed(() => Object.keys(props.rows[0] || {}))
</script>
