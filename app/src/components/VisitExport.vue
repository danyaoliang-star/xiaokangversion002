<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { saveAndroidPdf } from '../android'

const props = defineProps<{ memberId: number; name: string }>()
const today = new Date()
function localDate(day: Date) {
  return [day.getFullYear(), String(day.getMonth() + 1).padStart(2, '0'), String(day.getDate()).padStart(2, '0')].join('-')
}
const start = ref(localDate(new Date(today.getFullYear(), today.getMonth(), 1)))
const end = ref(localDate(today))
const indicators = ref(true)
const reports = ref(true)
const busy = ref(false)
const message = ref('')
const controller = new AbortController()
onBeforeUnmount(() => controller.abort())

async function download() {
  if (busy.value) return
  busy.value = true
  message.value = ''
  try {
    const params = new URLSearchParams({ start: start.value, end: end.value, indicators: String(indicators.value), report_list: String(reports.value) })
    const response = await fetch(`/api/v1/members/${props.memberId}/visit.pdf?${params}`, { signal: controller.signal })
    if (!response.ok) {
      const detail = (await response.json()).detail
      throw new Error(typeof detail === 'string' ? detail : '请核对所选日期')
    }
    const blob = await response.blob()
    if (controller.signal.aborted) return
    if (await saveAndroidPdf(blob, `${props.name}-复诊资料-${start.value}-${end.value}.pdf`)) {
      message.value = 'PDF 已生成，请在系统窗口选择保存位置'
      return
    }
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `${props.name}-复诊资料-${start.value}-${end.value}.pdf`
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 30000)
    message.value = 'PDF 已生成'
  } catch (error) {
    if (!controller.signal.aborted) message.value = error instanceof Error ? error.message : '下载失败，请重试'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <details class="my-card visit-export">
    <summary>导出复诊资料</summary>
    <form @submit.prevent="download">
      <p>{{ name }}的复诊 PDF 按测量日期和报告日期整理。</p>
      <label>开始日期<input v-model="start" type="date" required :max="end"></label>
      <label>结束日期<input v-model="end" type="date" required :min="start"></label>
      <label><input v-model="indicators" type="checkbox">已入档指标</label>
      <label><input v-model="reports" type="checkbox">报告目录</label>
      <button class="primary" :disabled="busy || (!indicators && !reports)">{{ busy ? '正在生成…' : '下载 PDF' }}</button>
      <span v-if="message" role="status">{{ message }}</span>
    </form>
  </details>
</template>

<style scoped>
summary { cursor: pointer; font-weight: 600; }
form { display: grid; gap: 12px; margin-top: 14px; }
label { display: flex; gap: 10px; align-items: center; }
input[type="checkbox"] { width: auto; }
</style>
