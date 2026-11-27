<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Activity, CalendarCheck, FileText, ClipboardPlus } from 'lucide-vue-next'
import type { MedicalReport } from './MedicalFolder.vue'
import { reportTitle } from '../report-labels'
import { clinicalDay, metricName, type Care, type Catalog, type Observation, type Plan } from '../health-overview'
const props = defineProps<{ day: string; reports: MedicalReport[]; records: Observation[]; plans: Plan[]; care: Care | null; catalog: Catalog }>()
defineEmits<{ report: [id: number]; metric: [code: string]; navigate: [page: string] }>()
const category = ref('all')
const limit = ref(30)
const kinds = {
  report: { title: '体检报告', icon: FileText, tone: 'purple' },
  metric: { title: '指标记录', icon: Activity, tone: 'mint' },
  plan: { title: '健康计划', icon: CalendarCheck, tone: 'blue' },
  followup: { title: '复查记录', icon: ClipboardPlus, tone: 'peach' },
  goal: { title: '医生目标', icon: Activity, tone: 'mint' },
}
type Event = { key: string; day: string; dateLabel: string; kind: keyof typeof kinds; title: string; note: string; target: string | number }
const events = computed(() => {
  const rows: Event[] = [
    ...props.reports.filter(row => row.created_at).map((row): Event => ({ key: 'r' + row.id, day: row.created_at.slice(0, 10), dateLabel: '上传日期', kind: 'report', title: '上传' + reportTitle(row), note: row.report_date ? '报告日期 ' + row.report_date : '报告日期待确认', target: row.id })),
    ...props.records.map((row): Event => ({ key: 'o' + row.id, day: row.measured_at.slice(0, 10), dateLabel: '测量日期', kind: 'metric', title: metricName(row.code, props.catalog) + ' ' + row.value + ' ' + (props.catalog[row.code]?.unit || ''), note: row.report_id ? '报告 #' + row.report_id : '手动记录 #' + row.id, target: row.code })),
    ...props.plans.flatMap((plan): Event[] => {
      const items: Event[] = []
      if (plan.start <= props.day) items.push({ key: 'p' + plan.id, day: plan.start, dateLabel: '计划开始日期', kind: 'plan', title: '开始计划 · ' + plan.title, note: plan.kind, target: '生活计划' })
      if (plan.continued_at) items.push({ key: 'pc' + plan.id, day: clinicalDay(new Date(plan.continued_at)), dateLabel: '续接确认日期', kind: 'plan', title: '确认续接计划 · ' + plan.title, note: plan.start + ' 至 ' + plan.end, target: '生活计划' })
      const completed = new Set(plan.logs.filter(log => log.state === '完成').map(log => log.day))
      const duration = Math.round((Date.parse(plan.end) - Date.parse(plan.start)) / 86400000) + 1
      if (plan.end <= props.day && completed.size === duration) items.push({ key: 'pd' + plan.id, day: plan.end, dateLabel: '最后执行日期', kind: 'plan', title: '完成计划 · ' + plan.title, note: '计划期间每天均已打卡', target: '生活计划' })
      return items
    }),
    ...(props.care?.followups || []).filter(row => row.state === 'done' && row.completed_at).map((row): Event => ({ key: 'f' + row.id, day: clinicalDay(new Date(row.completed_at!)), dateLabel: '完成日期', kind: 'followup', title: '完成复查 · ' + row.title, note: '原定 ' + row.due_date, target: '复查提醒' })),
    ...(props.care?.goals || []).map((row): Event => ({ key: 'g' + row.id, day: row.goal_date, dateLabel: '目标记录日期', kind: 'goal', title: '记录医生目标 · ' + metricName(row.code, props.catalog), note: row.condition + ' · ' + row.source, target: '慢病跟踪' })),
  ]
  return rows.filter(row => category.value === 'all' || row.kind === category.value).sort((a, b) => b.day.localeCompare(a.day))
})
watch(category, () => { limit.value = 30 })
</script>

<template>
  <section class="health-panel health-timeline">
    <div class="health-card-heading"><div><h2>健康时间轴</h2><p>按日期回看成员档案</p></div><select v-model="category" aria-label="筛选健康事件"><option value="all">全部事件</option><option v-for="(item, key) in kinds" :key="key" :value="key">{{ item.title }}</option></select></div>
    <ol v-if="events.length">
      <li v-for="event in events.slice(0, limit)" :key="event.key">
        <span class="health-icon" :class="kinds[event.kind].tone"><component :is="kinds[event.kind].icon" :size="17" /></span>
        <button @click="event.kind === 'report' ? $emit('report', Number(event.target)) : event.kind === 'metric' ? $emit('metric', String(event.target)) : $emit('navigate', String(event.target))">
          <small>{{ event.dateLabel }} · <time :datetime="event.day">{{ event.day }}</time></small>
          <b>{{ event.title }}</b><small>{{ event.note }}</small>
        </button>
      </li>
    </ol>
    <p v-else class="health-state">这个分类暂时没有健康事件。</p>
    <button v-if="events.length > limit" class="health-link" @click="limit += 30">显示更多记录</button>
  </section>
</template>
