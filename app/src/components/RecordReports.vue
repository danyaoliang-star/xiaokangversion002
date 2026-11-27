<script setup lang="ts">
import { ref, watch } from 'vue'
import { FileText, ChevronRight } from 'lucide-vue-next'
import type { MedicalReport } from './MedicalFolder.vue'
import { reportTitle } from '../report-labels'

const props = defineProps<{ reports: MedicalReport[]; memberId: number }>()
const emit = defineEmits<{ open: [report: MedicalReport] }>()
const missingPreviews = ref(new Set<number>())
watch(() => props.memberId, () => missingPreviews.value.clear())
function preview(report: MedicalReport) {
  const resource = report.mime.startsWith('image/') ? 'file' : 'thumbnail'
  return `/api/v1/members/${props.memberId}/reports/${report.id}/${resource}`
}
</script>

<template>
  <section class="card records-card">
    <div class="section-heading"><div><h2>检查报告</h2><p class="muted">点击预览查看原件与录入记录</p></div></div>
    <div class="record-report-grid">
      <button v-for="report in reports" :key="report.id" class="record-report-card" @click="emit('open', report)">
        <div class="record-report-preview">
          <img v-if="!missingPreviews.has(report.id)" :src="preview(report)" :alt="reportTitle(report) + '预览'" loading="lazy" @error="missingPreviews.add(report.id)">
          <span v-else class="record-report-placeholder"><FileText :size="32" />点击查看原件</span>
          <span v-if="report.mime === 'application/pdf'" class="record-report-type">PDF</span>
        </div>
        <div class="record-report-caption">
          <b>{{ reportTitle(report) }}</b>
          <time>{{ report.report_date || '报告日期待确认' }}</time>
          <span>{{ report.status }}<ChevronRight :size="15" /></span>
        </div>
      </button>
    </div>
    <p v-if="!reports.length" class="empty">报告原件会保存在这里，方便随时回查。</p>
  </section>
</template>

<style scoped>
.record-report-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 170px), 1fr)); gap: 14px; }
.record-report-card { display: flex; flex-direction: column; align-items: stretch; justify-content: flex-start; gap: 0; min-width: 0; padding: 0; overflow: hidden; text-align: left; border: 1px solid #e2e1f1; border-radius: 14px; background: #f8f8fd; color: #494564; }
.record-report-preview { position: relative; display: grid; place-items: center; height: 190px; padding: 10px; background: #eeedf7; }
.record-report-preview img { display: block; width: 100%; height: 100%; min-height: 0; object-fit: contain; border-radius: 5px; }
.record-report-placeholder { display: grid; justify-items: center; gap: 12px; font-size: 12px; color: #7b7893; }
.record-report-type { position: absolute; right: 10px; bottom: 10px; padding: 3px 6px; border-radius: 5px; background: #fff; font-size: 10px; }
.record-report-caption { display: grid; gap: 8px; padding: 14px; min-width: 0; }
.record-report-caption b { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; overflow-wrap: anywhere; line-height: 1.6; font-size: 14px; }
.record-report-caption time { font-size: 12px; color: #7b7893; }
.record-report-caption > span { display: flex; align-items: center; justify-content: space-between; gap: 6px; font-size: 12px; color: #7b7893; }
</style>
