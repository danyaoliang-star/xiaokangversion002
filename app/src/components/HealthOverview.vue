<script setup lang="ts">
import { computed } from 'vue'
import { Activity, ArrowUpRight, CalendarCheck, Check, ChevronRight, ClipboardPlus, FileText, HeartPulse, History, Users } from 'lucide-vue-next'
import HealthMetricCard from './HealthMetricCard.vue'
import HealthRing from './HealthRing.vue'
import { doneOn, hasPlannedRecord, recordKinds, type Care, type Catalog, type Observation, type Plan } from '../health-overview'

const props = defineProps<{
  day: string; dateLabel: string; memberName: string; catalog: Catalog; records: Observation[]
  plans: Plan[]; care: Care | null; carePending: boolean; canRead: boolean; canSupervise: boolean; canWrite: boolean; busy: boolean
  pinned: string[]; insight: string; insightSource: string; hasInsight: boolean; hasReport: boolean
}>()
const emit = defineEmits<{ navigate: [page: string]; metric: [code: string]; checkin: [plan: Plan]; upload: [] }>()
const logFor = (plan: Plan) => plan.logs.find(log => log.day === props.day)
const tasksRecorded = computed(() => props.plans.filter(plan => logFor(plan)).length)
function status(plan: Plan) {
  const log = logFor(plan)
  if (log?.goal_met != null) return log.goal_met ? '已达标' : '未达标'
  return log ? '已记录' : '待记录'
}
const requirements = computed(() => [...new Set(props.plans.map(plan => plan.kind).filter(kind => Object.hasOwn(recordKinds, kind)))])
const recorded = computed(() => requirements.value.filter(kind => hasPlannedRecord(kind, props.records, props.day)).length)
const followups = computed(() => props.care?.followups.filter(row => row.due_date === props.day && row.state !== 'cancelled') || [])
const medicine = computed(() => props.plans.filter(plan => plan.kind === '用药'))
const careDone = computed(() => followups.value.filter(row => row.state === 'done').length + medicine.value.filter(plan => doneOn(plan, props.day)).length)
const priority = (plan: Plan) => plan.kind === '用药' ? 0 : Object.hasOwn(recordKinds, plan.kind) ? 1 : 2
const preview = computed(() => props.plans.slice().sort((a, b) =>
  Number(!!logFor(a)) - Number(!!logFor(b)) || priority(a) - priority(b)
).slice(0, 3))
const reminder = computed(() => props.care?.followups.find(row => row.state === 'pending'))
const shortcuts = computed(() => [
  { title: '体检报告', subtitle: '上传、解读与归档', icon: FileText, page: '病历夹', tone: 'purple', visible: props.canRead },
  { title: '慢病管理', subtitle: '追踪指标与医生目标', icon: Activity, page: '慢病跟踪', tone: 'mint', visible: props.canRead },
  { title: '复查提醒', subtitle: reminder.value ? reminder.value.due_date + ' · ' + reminder.value.title : '安排与完成记录', icon: ClipboardPlus, page: '复查提醒', tone: 'peach', visible: props.canRead },
  { title: '家庭健康', subtitle: '成员档案与家庭对照', icon: Users, page: '家庭成员', tone: 'blue', visible: true },
].filter(item => item.visible))
</script>

<template>
  <div class="health-dashboard">
    <section class="health-panel">
      <div class="health-card-heading"><div><h2>今日健康概览</h2><p>{{ dateLabel }} · {{ memberName }}</p></div><span class="health-icon blue"><Activity :size="20" /></span></div>
      <div class="health-ring-grid">
        <HealthRing label="今日任务记录" color="#5365f5" :done="tasksRecorded" :total="plans.length" :unavailable="!canSupervise" />
        <HealthRing label="健康数据记录" color="#22b99a" :done="recorded" :total="requirements.length" empty="暂无记录任务" :unavailable="!canRead || !canSupervise" />
        <HealthRing label="复查与用药计划" color="#f69a56" :done="careDone" :total="followups.length + medicine.length" :unavailable="!care || !canSupervise" :loading="carePending" />
      </div>
    </section>
    <section v-if="canRead" class="health-panel health-ai-panel">
      <div class="health-card-heading"><span class="health-icon health-ai-icon"><HeartPulse :size="24" /></span><div><h2>小康健康洞察</h2><p>{{ insightSource }}</p></div></div>
      <p class="health-insight-excerpt">{{ insight }}</p>
      <div class="health-insight-actions">
        <button v-if="hasInsight" class="health-link" @click="emit('navigate', '健康洞察')">查看详细分析 <ArrowUpRight :size="16" /></button>
        <button v-else class="health-link" @click="canWrite && !hasReport ? emit('upload') : emit('navigate', '病历夹')">{{ canWrite && !hasReport ? '上传体检报告' : '查看体检报告' }} <ArrowUpRight :size="16" /></button>
      </div>
      <small v-if="!hasInsight && canWrite && !hasReport" class="muted">报告原图将上传至云端识别。</small>
    </section>
    <section v-if="canRead">
      <div class="health-group-heading"><h2>健康指标</h2><button class="health-link" @click="emit('navigate', '全部指标')">查看全部指标 <ChevronRight :size="15" /></button></div>
      <div class="health-card-grid"><HealthMetricCard v-for="code in pinned" :key="code" :code="code" :catalog="catalog" :records="records" @open="emit('metric', $event)" /></div>
    </section>
    <section class="health-panel">
      <div class="health-card-heading"><div><h2>今日健康计划</h2><p>{{ canSupervise ? '已记录 ' + tasksRecorded + '/' + plans.length + ' 项' : '当前账号未获计划查看权限' }}</p></div><button class="health-link" @click="emit('navigate', '生活计划')">查看全部计划 <ChevronRight :size="15" /></button></div>
      <template v-if="canSupervise && plans.length">
        <progress class="health-plan-progress" :value="tasksRecorded" :max="plans.length" aria-label="今日计划记录进度" />
        <ul class="health-plan-list">
          <li v-for="plan in preview" :key="plan.id">
            <span class="health-icon" :class="logFor(plan) ? 'mint' : 'blue'"><component :is="logFor(plan) ? Check : CalendarCheck" :size="16" /></span>
            <span><b>{{ plan.title }}</b><small>{{ plan.kind }} · {{ status(plan) }}</small></span>
            <button v-if="canWrite && !logFor(plan)" class="health-checkin" :disabled="busy" @click="emit('checkin', plan)">打卡</button>
          </li>
        </ul>
      </template>
      <p v-else-if="canSupervise" class="health-state">今天还没有健康任务。</p>
    </section>
    <section>
      <div class="health-group-heading"><h2>健康管理</h2><button class="health-link" @click="emit('navigate', '健康时间轴')"><History :size="15" /> 健康时间轴</button></div>
      <div class="health-card-grid">
        <button v-for="item in shortcuts" :key="item.page" class="health-shortcut" @click="emit('navigate', item.page)">
          <span class="health-icon" :class="item.tone"><component :is="item.icon" :size="18" /></span>
          <span><b>{{ item.title }}</b><small>{{ item.subtitle }}</small></span><ChevronRight :size="14" />
        </button>
      </div>
    </section>
  </div>
</template>
