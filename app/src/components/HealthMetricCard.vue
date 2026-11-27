<script setup lang="ts">
import { computed } from 'vue'
import { Activity, ChevronRight, Droplets, FlaskConical, Scale } from 'lucide-vue-next'
import { comparable, formatDelta, metricName, metricResult, type Catalog, type Observation } from '../health-overview'
const props = defineProps<{ code: string; catalog: Catalog; records: Observation[] }>()
defineEmits<{ open: [code: string] }>()
const appearances = {
  bp: { icon: Activity, color: '#b84968', tint: '#fff1f5' },
  fbg: { icon: Droplets, color: '#087a67', tint: '#e9f8f3' },
  ldl: { icon: FlaskConical, color: '#5c4cc8', tint: '#f1eeff' },
  weight: { icon: Scale, color: '#945021', tint: '#fff3e8' },
}
const style = computed(() => appearances[props.code as keyof typeof appearances] || appearances.ldl)
const data = computed(() => metricResult(props.code, props.records))
const latest = computed(() => data.value.rows[0])
const series = computed(() => comparable(data.value.rows))
const unit = computed(() => props.catalog[props.code === 'bp' ? 'sbp' : props.code]?.unit)
const delta = computed(() => {
  if (series.value.length < 2) return ''
  const previous = series.value[1]
  const first = formatDelta(series.value[0].value - previous.value)
  if (props.code !== 'bp') return first
  return first + ' / ' + formatDelta(data.value.paired[0].value - data.value.paired[data.value.rows.indexOf(previous)].value)
})
const chartRows = computed(() => {
  return data.value.rows
    .slice()
    .sort((a, b) => observationOrder(b.measured_at) - observationOrder(a.measured_at))
    .filter((row, index, rows) => index === 0 || row.measured_at !== rows[index - 1].measured_at)
    .slice(0, 8)
})
function observationOrder(value: string) {
  return Date.parse((value.length === 10 ? value + 'T00:00' : value) + '+08:00')
}
const bars = computed(() => {
  if (!chartRows.value.length) return []
  const rows = chartRows.value.slice().reverse()
  const values = rows.map(row => props.code === 'bp'
    ? [row.value, data.value.paired[data.value.rows.indexOf(row)].value]
    : [row.value])
  const flat = values.flat()
  const low = Math.min(...flat), high = Math.max(...flat)
  const count = rows.length, groupWidth = 136 / count
  return values.flatMap((group, index) => group.map((value, subIndex) => {
    const width = group.length > 1 ? Math.min(5, groupWidth * .28) : Math.min(9, groupWidth * .48)
    const height = high === low ? 20 : 7 + (value - low) / (high - low) * 22
    const gap = group.length > 1 ? 1 : 0
    const groupBarsWidth = group.length * width + (group.length - 1) * gap
    return { x: 2 + index * groupWidth + (groupWidth - groupBarsWidth) / 2 + subIndex * (width + gap), y: 33 - height, width, height }
  }))
})
</script>

<template>
  <button class="health-metric-card" :style="{ '--metric': style.color, '--tint': style.tint }" @click="$emit('open', code)">
    <span class="health-metric-label"><i><component :is="style.icon" :size="15" /></i><b>{{ metricName(code, catalog) }}</b><ChevronRight :size="15" /></span>
    <template v-if="latest">
      <span class="health-metric-number"><strong>{{ latest.value }}<template v-if="code === 'bp'">/{{ data.paired[0].value }}</template></strong><small>{{ unit }}</small></span>
      <span v-if="delta" class="health-metric-meta">较上次 {{ delta }} {{ unit }}</span>
      <svg v-if="bars.length" class="health-sparkline" viewBox="0 0 140 36" aria-hidden="true">
        <rect v-for="(bar, index) in bars" :key="index" v-bind="bar" rx="3" fill="currentColor" :fill-opacity="code === 'bp' && index % 2 ? .48 : .9" />
      </svg>
      <span class="health-metric-meta health-metric-date">{{ latest.measured_at.slice(0, 10) }}</span>
    </template>
    <template v-else>
      <span class="health-metric-empty">{{ code === 'bp' && records.some(row => ['sbp', 'dbp'].includes(row.code)) ? '已有单项记录' : '暂无记录' }}</span>
      <span class="health-metric-meta">查看详情</span>
    </template>
  </button>
</template>
