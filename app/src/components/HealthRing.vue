<script setup lang="ts">
import { computed } from 'vue'
const props = defineProps<{ label: string; done: number; total: number; color: string; empty?: string; unavailable?: boolean; loading?: boolean }>()
const percent = computed(() => props.total ? Math.round(props.done / props.total * 100) : 0)
</script>

<template>
  <div class="health-ring" :style="{ '--ring': color }">
    <div class="health-ring-dial" :class="{ 'is-empty': !total || unavailable || loading }" :style="{ '--fill': (unavailable || loading ? 0 : percent) + '%' }">
      <strong v-if="total && !unavailable && !loading">{{ percent }}<small>%</small></strong>
      <span v-else>—</span>
    </div>
    <b>{{ label }}</b>
    <small>{{ loading ? '正在读取' : unavailable ? '暂不可查看' : total ? done + '/' + total + ' 项' : empty || '暂无安排' }}</small>
  </div>
</template>
