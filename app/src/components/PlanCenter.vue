<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { CalendarDays, ChevronLeft, ChevronRight, Plus, Sparkles, Clock3 } from 'lucide-vue-next'
import { frequencyLabel, planKinds, planModeLabels, plannedOn, type Plan, type PlanMode, type PlanLog } from '../health-overview'
import PlanSheet from './PlanSheet.vue'
import PlanWeekly from './PlanWeekly.vue'
import PlanWizard from './PlanWizard.vue'
import PlanScheduleFields from './PlanScheduleFields.vue'
import LifestyleAdvice from './LifestyleAdvice.vue'

const props = defineProps<{
  memberId: number; today: string; plans: Plan[]; canRead: boolean; canWrite: boolean; canSupervise: boolean
  request: (path: string, options?: RequestInit) => Promise<any>; refresh: () => Promise<void>; refreshKey: number
}>()
const emit = defineEmits<{ reports: [] }>()
const tabs = ['今日', '日历', '我的计划'] as const
const tab = ref<typeof tabs[number]>('今日')
const panel = ref<'choose' | 'templates' | 'create' | 'edit' | 'weekly' | 'reports' | 'wizard' | null>(null)
const canManage = computed(() => props.canWrite && props.canSupervise)
const mode = ref<'week' | 'month'>('week')
const selected = ref(props.today)
const day = computed(() => tab.value === '今日' ? props.today : selected.value)
const base = computed(() => '/members/' + props.memberId + '/plans')
const tasks = computed(() => props.plans.filter(plan => plannedOn(plan, day.value)))
const logFor = (plan: Plan, date = day.value) => date <= props.today ? plan.logs.find(log => log.day === date) : undefined
const recorded = computed(() => tasks.value.filter(plan => Boolean(logFor(plan))))
const taskGroups = computed(() => [
  { name: day.value > props.today ? '待执行' : '待记录', items: tasks.value.filter(plan => !logFor(plan)) },
  { name: '已记录', items: recorded.value },
].filter(group => group.items.length))
const modeFor = (plan: Plan) => plan.input_mode || 'completion'
const numberMode = (mode: PlanMode | '') => mode === 'number' || mode === 'count'
function resultLabel(log?: PlanLog) {
  if (log?.goal_met === true) return '已达标'
  if (log?.goal_met === false) return '未达标'
  return log?.state === '完成' ? '已记录' : log?.state || '已记录'
}
const rate = (value?: number | null) => value == null ? '暂无数据' : value + '%'
const clock = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
const timeNow = ref(clock.format(new Date()))
let timer: ReturnType<typeof setInterval> | undefined
onMounted(() => { timer = setInterval(() => { timeNow.value = clock.format(new Date()) }, 30000) })
onUnmounted(() => clearInterval(timer))
const templates = [
  { title: '今天是否吃了蔬菜', kind: '饮食', input_mode: 'yes_no' },
  { title: '记录日常活动时间', kind: '运动', input_mode: 'number', target_unit: '分钟' },
  { title: '记录每日饮水量', kind: '饮食', input_mode: 'number', target_unit: '毫升' },
  { title: '记录睡眠时长', kind: '作息', input_mode: 'number', target_unit: '小时' },
  { title: '记录血压', kind: '血压记录', input_mode: 'blood_pressure' },
  { title: '记录一餐的搭配', kind: '饮食', input_mode: 'record' },
] as const
const groups = [
  { title: '进行中', states: ['active'] },
  { title: '已暂停', states: ['paused'] },
  { title: '待开始', states: ['upcoming'] },
  { title: '已结束', states: ['ended'] },
  { title: '已归档', states: ['archived'] },
]
const label = (state?: string) => state === '完成' ? '已完成' : state || '未填写'
const statusOptions = ['完成', '部分完成', '未完成', '跳过']
const busy = ref(false)
const error = ref('')
const notice = ref('')
const recovery = ref<(() => void) | null>(null)
const region = ref<HTMLElement>()
const openLog = ref<number | null>(null)
watch(openLog, () => { error.value = ''; recovery.value = null })
const sheetMode = ref<'quick' | 'detail'>('detail')
const logDate = ref(props.today)
const activeTask = computed(() => props.plans.find(plan => plan.id === openLog.value))
const menuPlan = ref<Plan>()
const undo = ref<{ path: string; submitted_at: string; quick_key: string }>()
let undoTimer: ReturnType<typeof setTimeout>
onUnmounted(() => clearTimeout(undoTimer))
let createKey = ''
function newRequestKey() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('')
}
const logForm = ref({ systolic: null as number | null, diastolic: null as number | null, state: '完成', amount: null as number | null, unit: '', note: '', answer: null as boolean | null })
const history = ref<PlanLog[] | null>(null)
const emptyPlan = () => ({
  title: '', kind: '运动', start: props.today, end: add(props.today, 6), note: '',
  input_mode: 'number' as PlanMode | null, target_amount: null as number | null,
  target_unit: '分钟', weekdays: null as number | null, reminder_time: null as string | null,
})
const planForm = ref<ReturnType<typeof emptyPlan>>()
const editing = ref<Plan>()
const detail = ref<number>()
const healthBasis = ref<{ planId: number; goal: string; evidence: { id: number; name: string; date: string; value: number; unit: string }[] }>()
function showHealthBasis(plan: Plan) {
  void run(async () => {
    const basis = await props.request(base.value + '/' + plan.id + '/health-basis')
    healthBasis.value = { planId: plan.id, ...basis }
  })
}
const asDate = (value: string) => new Date(value + 'T12:00:00Z')
const iso = (date: Date) => date.toISOString().slice(0, 10)
function add(value: string, count: number) {
  const date = asDate(value)
  date.setUTCDate(date.getUTCDate() + count)
  return iso(date)
}
const monday = (value: string) => add(value, -((asDate(value).getUTCDay() + 6) % 7))
type Summary = { total: number; recorded: number; goal_met: number; goal_assessed: number; goal_rate: number | null; record_rate: number | null }
const summary = ref<{daily: (Summary & {day: string})[]; execution: Summary; streak: number}>()
let requestVersion = 0
const summaryError = ref('')
async function loadSummary() {
  const version = ++requestVersion
  const date = day.value
  summary.value = undefined
  summaryError.value = ''
  if (!props.canSupervise) return
  try {
    const data = await props.request('/members/' + props.memberId + '/plan-calendar?day=' + date)
    if (version === requestVersion) summary.value = data
  } catch (cause) {
    if (version === requestVersion) summaryError.value = (cause as Error).message
  }
}
watch([day, () => props.plans, () => props.canSupervise], loadSummary, {immediate: true})
onUnmounted(() => { requestVersion++ })
const todayStats = computed(() => summary.value?.daily.find(entry => entry.day === props.today))
const selectedWeek = computed(() => summary.value?.execution)
const streak = computed(() => summary.value?.streak)
const calendar = computed(() => {
  if (mode.value === 'week') return Array.from({ length: 7 }, (_, index) => add(monday(selected.value), index))
  const first = selected.value.slice(0, 7) + '-01'
  const month = asDate(first)
  month.setUTCMonth(month.getUTCMonth() + 1)
  const end = add(monday(iso(month)), iso(month) === monday(iso(month)) ? -1 : 6)
  const start = monday(first)
  const count = Math.round((asDate(end).getTime() - asDate(start).getTime()) / 86400000) + 1
  return Array.from({ length: count }, (_, index) => add(start, index))
})
const formatted = (value: string) => new Intl.DateTimeFormat('zh-CN', { month: 'long', day: 'numeric', weekday: 'short', timeZone: 'UTC' }).format(asDate(value))
function dayMark(date: string) {
  const rows = props.plans.filter(plan => plannedOn(plan, date))
  if (!rows.length) return { class: '', label: '无安排' }
  if (date > props.today) return { class: 'scheduled', label: '有安排' }
  const logs = rows.map(plan => logFor(plan, date))
  if (logs.every(Boolean)) return { class: 'done', label: '全部已记录' }
  if (logs.some(Boolean)) return { class: 'recorded', label: '有执行记录' }
  return { class: 'pending', label: '待记录' }
}
function shift(direction: number) {
  if (mode.value === 'week') selected.value = add(selected.value, direction * 7)
  else {
    const date = asDate(selected.value.slice(0, 7) + '-01')
    date.setUTCMonth(date.getUTCMonth() + direction)
    selected.value = iso(date)
  }
}
watch([day, tab], () => { openLog.value = null; history.value = null; error.value = ''; recovery.value = null })
function showTab(value: typeof tabs[number]) {
  tab.value = value
  panel.value = null
  error.value = ''
  notice.value = ''
}
async function showPanel(value: typeof panel.value, plan?: Plan) {
  error.value = ''; recovery.value = null; notice.value = ''; editing.value = plan
  if (value === 'edit' && plan) planForm.value = {
    title: plan.title, kind: plan.kind, start: plan.start, end: plan.end, note: plan.note,
    input_mode: plan.input_mode ?? null, target_amount: plan.target_amount ?? null, target_unit: plan.target_unit || '',
    weekdays: plan.weekdays ?? null, reminder_time: plan.reminder_time ?? null,
  }
  if (value === 'create') {
    planForm.value = emptyPlan()
    createKey = newRequestKey()
  }
  timeNow.value = clock.format(new Date())
  panel.value = value
  await nextTick()
  region.value?.scrollIntoView({ block: 'start' })
}
async function run(work: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = ''; recovery.value = null; notice.value = ''
  try { await work() }
  catch (cause) {
    error.value = (cause as Error).message
    recovery.value = (cause as { status?: number }).status === 409
      ? () => void run(async () => { await props.refresh(); openLog.value = null; history.value = null; menuPlan.value = undefined; panel.value = null })
      : () => void run(work)
  } finally { busy.value = false }
}
async function mutate(path: string, method: string, body: unknown, onSaved: (result: any) => void) {
  await run(async () => {
    const result = await props.request(path, { method, body: JSON.stringify(body) })
    onSaved(result)
    try { await props.refresh() }
    catch (cause) {
      error.value = (cause as Error).message
      recovery.value = () => void run(props.refresh)
    }
  })
}
async function useTemplate(template: typeof templates[number]) {
  await showPanel('create')
  planForm.value = { ...emptyPlan(), ...template }
}
function loadLog(plan: Plan) {
  const log = logFor(plan, logDate.value)
  logForm.value = { state: modeFor(plan) === 'completion' ? log?.state || '完成' : log?.state === '跳过' ? '跳过' : '完成',
    systolic: log?.systolic ?? null, diastolic: log?.diastolic ?? null,
    amount: log?.amount ?? null, unit: log?.unit || '', note: log?.note || '', answer: log?.answer ?? null }
  history.value = null
}
function changeLog(plan: Plan, quick = false) {
  logDate.value = day.value
  sheetMode.value = quick && ['completion', 'yes_no'].includes(modeFor(plan)) ? 'quick' : 'detail'
  openLog.value = plan.id
  loadLog(plan)
}
function saveLog(plan: Plan, quickState?: string, answer?: boolean) {
  const path = base.value + '/' + plan.id + '/logs/' + logDate.value
  const quickKey = quickState ? newRequestKey() : undefined
  const payload = quickState ? { state: quickState, answer, quick_key: quickKey } : {
    ...logForm.value, amount: typeof logForm.value.amount === 'number' ? logForm.value.amount : null,
    systolic: Number(logForm.value.systolic) || null, diastolic: Number(logForm.value.diastolic) || null,
  }
  void mutate(path, 'PUT', { ...payload, revision: logFor(plan, logDate.value)?.revision ?? 0 }, result => {
    openLog.value = null
    if (quickKey && result.revision === 1) {
      undo.value = { path, submitted_at: result.submitted_at, quick_key: quickKey }
      clearTimeout(undoTimer)
      undoTimer = setTimeout(() => { undo.value = undefined }, 15000)
    } else notice.value = '记录已保存'
  })
}
function undoQuick() {
  const receipt = undo.value
  if (receipt) void mutate(receipt.path + '/undo', 'POST', { submitted_at: receipt.submitted_at, quick_key: receipt.quick_key }, () => {
    undo.value = undefined
    notice.value = '已撤销记录'
  })
}
function nextScheduled(plan: Plan) {
  if (plan.status === 'paused' || plan.status === 'archived' || plan.status === 'ended') return '暂无排期'
  for (let date = plan.start > props.today ? plan.start : props.today; date <= plan.end; date = add(date, 1)) {
    if (plannedOn(plan, date) && !logFor(plan, date)) return (date === props.today ? '今天' : date) + (plan.reminder_time ? ' ' + plan.reminder_time : '')
  }
  return '本周期已无待执行任务'
}
function showHistory(plan: Plan) {
  const path = base.value + '/' + plan.id + '/logs/' + logDate.value + '/history'
  void run(async () => {
    history.value = await props.request(path)
    openLog.value = plan.id
  })
}
function defaultRecordingMode() {
  const form = planForm.value
  if (!form || editing.value) return
  const defaults: Record<string, [PlanMode, string]> = {
    '运动': ['number', '分钟'], '饮食': ['record', ''], '血压记录': ['blood_pressure', ''], '作息': ['number', '小时'],
  }
  const [mode, unit] = defaults[form.kind] || ['completion', '']
  Object.assign(form, { input_mode: mode, target_unit: unit, target_amount: null })
}
function savePlan() {
  const plan = editing.value
  const form = planForm.value
  if (!form) return
  const measured = numberMode(form.input_mode || '')
  void mutate(base.value + (plan ? '/' + plan.id : ''), plan ? 'PUT' : 'POST', {
    ...form, reminder_time: form.reminder_time || null,
    target_amount: measured && typeof form.target_amount === 'number' ? form.target_amount : null,
    target_unit: measured ? form.target_unit || null : null, ...(plan ? { revision: plan.revision } : { request_key: createKey }),
  }, () => { panel.value = null; notice.value = '计划已保存' })
}
function lifecycle(plan: Plan, action: string) {
  void mutate(base.value + '/' + plan.id + '/lifecycle', 'POST', { action, revision: plan.revision },
    () => { menuPlan.value = undefined; notice.value = '计划状态已更新' })
}
const displayTime = (value?: string | null) => value
  ? new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', dateStyle: 'short', timeStyle: 'short' }).format(new Date(value))
  : '旧记录，时间未知'
</script>

<template>
  <section class="plan-center" aria-label="生活计划">
    <p v-if="!canSupervise" class="card plan-empty">当前成员需要授予计划监督权限。</p>
    <template v-else>
      <nav class="plan-tabs" aria-label="计划页面">
        <button v-for="item in tabs" :key="item" :aria-current="tab === item && !panel ? 'page' : undefined"
          :disabled="busy" @click="showTab(item)">{{ item }}</button>
      </nav>
      <p v-if="summaryError" class="message error" role="alert">统计加载失败 <button class="text-link" @click="loadSummary">重新加载</button></p>
      <div v-if="undo" class="undo-toast" role="status">记录已保存 <button class="text-link" :disabled="busy" @click="undoQuick">撤销</button></div>
      <p v-if="notice" class="message success" role="status">{{ notice }}</p>
      <div v-if="error" class="message error" role="alert">{{ error }}
        <button v-if="recovery" class="text-link" @click="recovery()">重试</button>
      </div>
      <div v-if="panel" ref="region" class="plan-stack">
        <button class="text-link plan-back" :disabled="busy" @click="showPanel(null)">‹ 返回{{ tab }}</button>
        <PlanWeekly v-if="panel === 'weekly'" :member-id="memberId" :can-write="canManage" :can-read="canRead"
          :can-supervise="canSupervise" :request="request" :refresh-key="refreshKey" @changed="run(refresh)" />
        <PlanWizard v-else-if="panel === 'wizard'" :member-id="memberId" :today="today"
          :request="request" @changed="run(refresh)" />
        <LifestyleAdvice v-else-if="panel === 'reports'" :member-id="memberId" :can-read="canRead"
          :can-write="canManage" :can-supervise="canSupervise" :request="request" @changed="run(refresh)" @reports="emit('reports')" />
        <section v-else-if="panel === 'choose'" class="card plan-stack">
          <h2>制定新计划</h2>
          <button v-if="canRead" class="primary" @click="showPanel('wizard')"><Sparkles :size="17" /> AI 根据健康情况生成</button>
          <button class="secondary" @click="showPanel('create')">手动创建</button>
          <button class="secondary" @click="showPanel('templates')">推荐计划模板</button>
          <button v-if="canRead" class="text-link" @click="showPanel('reports')">查看体检报告建议</button>
        </section>
        <section v-else-if="panel === 'templates'" class="card plan-stack">
          <h2>推荐计划模板</h2>
          <button v-for="template in templates" :key="template.title" class="secondary" @click="useTemplate(template)">
            {{ template.title }} · {{ planModeLabels[template.input_mode] }}
          </button>
        </section>
        <form v-else-if="planForm && (panel === 'create' || panel === 'edit')" class="card plan-stack" @submit.prevent="savePlan">
          <h2>{{ panel === 'edit' ? '调整计划' : '手动创建计划' }}</h2>
          <label>计划名称<input v-model.trim="planForm.title" required maxlength="100"></label>
          <label>类型<select v-model="planForm.kind" @change="defaultRecordingMode"><option v-for="kind in planKinds" :key="kind">{{ kind }}</option></select></label>
          <div class="plan-fields">
            <label>开始日期<input v-model="planForm.start" type="date" required></label>
            <label>结束日期<input v-model="planForm.end" type="date" :min="planForm.start" required></label>
          </div>
          <label>打卡方式<select v-model="planForm.input_mode" :disabled="!!editing?.logs.length">
            <option v-if="editing && !editing.input_mode" :value="null">沿用原打卡方式</option>
            <option v-for="(name, mode) in planModeLabels" :key="mode" :value="mode">{{ name }}</option>
          </select></label>
          <div v-if="numberMode(planForm.input_mode || '')" class="plan-fields">
            <label>达标下限（选填）<input v-model.number="planForm.target_amount" :disabled="!!editing?.logs.length"
              type="number" :min="planForm.input_mode === 'count' ? 1 : 0.01" max="1000000" :step="planForm.input_mode === 'count' ? 1 : 'any'"></label>
            <label>单位<input v-model.trim="planForm.target_unit" :disabled="!!editing?.logs.length" maxlength="24" placeholder="分钟、次等"></label>
          </div>
          <PlanScheduleFields v-model:weekdays="planForm.weekdays" v-model:reminder="planForm.reminder_time"
            :disabled="busy" :lock-weekdays="!!editing && (editing.start < today || !!editing.logs.length)" />
          <label>执行说明<textarea v-model="planForm.note" maxlength="500" rows="3" /></label>
          <button class="primary" :disabled="busy">{{ busy ? '正在保存…' : '保存计划' }}</button>
        </form>
      </div>
      <template v-else-if="tab !== '我的计划'">
        <section v-if="tab === '今日'" class="card plan-hero">
          <small class="muted">{{ formatted(today) }}</small>
          <div class="plan-heading">
            <div><h2>今日健康任务</h2><p>已记录 {{ recorded.length }}/{{ tasks.length }}</p></div>
            <div class="hero-rate"><strong>{{ rate(todayStats?.record_rate) }}</strong><small>记录完成率</small></div>
          </div>
          <progress v-if="tasks.length" :value="recorded.length" :max="tasks.length" aria-label="今日记录进度" />
          <div class="plan-heading goal-meta"><span>待记录 {{ tasks.length - recorded.length }} 项</span><span>连续记录 {{ streak == null ? '—' : streak + ' 天' }}</span></div>
          <details><summary>统计说明</summary><p>记录率按到期任务计算。今日达标 {{ rate(todayStats?.goal_rate) }}，共 {{ todayStats?.goal_assessed ?? '—' }} 项有判定依据。连续记录从今天起向前计数，今天尚未记录时从昨天起算，每天至少有一条有效记录。</p></details>
        </section>
        <section v-else class="card plan-stack">
          <header class="plan-heading">
            <h2><CalendarDays :size="18" /> {{ selected.slice(0, 7).replace('-', ' 年 ') }} 月</h2>
            <div class="plan-actions">
              <button class="secondary" :aria-pressed="mode === 'week'" @click="mode = 'week'">周</button>
              <button class="secondary" :aria-pressed="mode === 'month'" @click="mode = 'month'">月</button>
            </div>
          </header>
          <div class="plan-heading">
            <button class="icon-btn" :disabled="busy" aria-label="上一周期" @click="shift(-1)"><ChevronLeft :size="20" /></button>
            <button class="text-link" :disabled="busy" @click="selected = today">回到今天</button>
            <button class="icon-btn" :disabled="busy" aria-label="下一周期" @click="shift(1)"><ChevronRight :size="20" /></button>
          </div>
          <div class="plan-calendar">
            <span v-for="weekday in '一二三四五六日'" :key="weekday" class="calendar-weekday">{{ weekday }}</span>
            <button v-for="date in calendar" :key="date" :disabled="busy" :aria-pressed="date === selected"
              :aria-label="date + ' ' + dayMark(date).label" :class="[dayMark(date).class, { outside: mode === 'month' && date.slice(0, 7) !== selected.slice(0, 7) }]"
              @click="selected = date">{{ Number(date.slice(8)) }}<span /></button>
          </div>
          <div class="calendar-legend" aria-label="日历图例"><span class="done">全部记录</span><span class="recorded">部分记录</span><span class="pending">待记录</span><span class="scheduled">未来安排</span></div>
          <div class="plan-summary">
            <span><b>{{ rate(selectedWeek?.record_rate) }}</b>本周记录率</span>
            <span><b>{{ rate(selectedWeek?.goal_rate) }}</b>本周达标率</span>
            <span><b>{{ streak == null ? '—' : streak + ' 天' }}</b>连续记录</span>
          </div>
        </section>
        <section class="plan-stack">
          <header class="plan-heading"><h2>{{ tab === '今日' ? '今日任务' : formatted(day) + '任务' }}</h2><small class="muted">共 {{ tasks.length }} 项</small></header>
          <p v-if="!tasks.length" class="card plan-empty">这一天没有安排。</p>
          <details v-for="group in taskGroups" :key="day + group.name" class="task-group"
            :open="group.name !== '已记录' || tab === '日历'">
            <summary>{{ group.name }} <small>{{ group.items.length }}</small></summary>
            <div class="task-list">
              <article v-for="plan in group.items" :key="plan.id" class="card plan-task compact-task">
                <header class="plan-heading">
                  <div class="task-main">
                    <h3><button class="task-title" type="button" :disabled="busy" :aria-expanded="openLog === plan.id"
                      @click="openLog === plan.id ? openLog = null : changeLog(plan)">{{ plan.title }}</button></h3>
                    <small class="muted">{{ plan.kind }} · {{ frequencyLabel(plan.weekdays) }}{{ plan.reminder_time ? ' · ' + plan.reminder_time : '' }}{{ plan.target_amount != null ? ' · ≥ ' + plan.target_amount + (plan.target_unit || '') : '' }}</small>
                    <span v-if="logFor(plan)" class="task-result">{{ resultLabel(logFor(plan)) }}</span>
                    <small v-else-if="day === today && plan.reminder_time && plan.reminder_time <= timeNow" class="due-hint"><Clock3 :size="12" /> 到提醒时间</small>
                  </div>
                  <button v-if="logFor(plan) || day > today" class="secondary task-action" :disabled="busy" @click="changeLog(plan)">
                    {{ logFor(plan) ? '查看记录' : '详情' }}
                  </button>
                  <button v-else-if="canManage" class="primary task-action" :disabled="busy" @click="changeLog(plan, true)">
                    {{ day < today ? '补录' : '记录' }}
                  </button>
                </header>
              </article>
            </div>
          </details>
          <button v-if="tab === '今日' && canManage" class="primary" @click="showPanel('choose')"><Plus :size="16" /> 制定新计划</button>
        </section>
        <button class="secondary" :disabled="busy" @click="showPanel('weekly')">查看每周回顾</button>
      </template>
      <template v-else>
        <header class="plan-heading">
          <h2>我的计划</h2>
          <button v-if="canManage" class="primary" @click="showPanel('choose')"><Plus :size="16" /> 制定新计划</button>
        </header>
        <button v-if="canManage" class="secondary" @click="showPanel('templates')">推荐计划模板</button>
        <p v-if="!plans.length" class="card plan-empty">暂无计划</p>
        <section v-for="group in groups.filter(g => plans.some(p => g.states.includes(p.status || 'active')))" :key="group.title" class="plan-stack">
          <h3>{{ group.title }}</h3>
          <article v-for="plan in plans.filter(item => group.states.includes(item.status || 'active'))" :key="plan.id" class="card plan-task">
            <button class="plan-detail-button" :aria-expanded="detail === plan.id" @click="detail = detail === plan.id ? undefined : plan.id">
              <strong>{{ plan.title }}</strong><span>{{ plan.kind }} · {{ group.title }}</span>
            </button>
            <p class="goal-meta">{{ frequencyLabel(plan.weekdays) }} · 已记录 {{ plan.statistics?.recorded ?? 0 }}/{{ plan.statistics?.scheduled ?? 0 }} 次
              · 下次 {{ nextScheduled(plan) }}
              <span v-if="plan.statistics?.goal_assessed"> · 达标 {{ rate(plan.statistics.goal_rate) }}</span>
            </p>
            <div class="plan-actions">
              <button class="text-link" @click="detail = detail === plan.id ? undefined : plan.id">{{ detail === plan.id ? '收起详情' : '查看详情' }}</button>
              <button v-if="canManage && plan.status !== 'archived'" class="text-link" @click="menuPlan = plan">更多操作</button>
            </div>
            <div v-if="detail === plan.id" class="plan-stack">
              <p>计划周期 {{ plan.start }} 至 {{ plan.end }}</p>
              <p v-if="plan.note">{{ plan.note }}</p>
              <p v-if="plan.basis" class="muted">制定依据 · {{ plan.basis }}</p>
              <button v-if="canRead && plan.wizard_draft_id && healthBasis?.planId !== plan.id" class="text-link"
                :disabled="busy" @click="showHealthBasis(plan)">查看生成时使用的健康依据</button>
              <div v-if="canRead && healthBasis?.planId === plan.id" class="plan-stack">
                <p>生成目标 · {{ healthBasis.goal }}</p>
                <ul v-if="healthBasis.evidence.length" class="plan-history">
                  <li v-for="item in healthBasis.evidence" :key="item.id">{{ item.date }} · {{ item.name }} {{ item.value }} {{ item.unit }}</li>
                </ul>
                <p v-else class="muted">该任务依据所选目标和偏好生成。</p>
              </div>
              <p v-if="plan.reminder_time" class="muted">站内提醒 {{ plan.reminder_time }}</p>
              <p v-if="plan.ended_on" class="muted">有效排期截至 {{ plan.ended_on }}</p>
              <p v-if="plan.statistics">到期 {{ plan.statistics.total }} 次 · 记录率 {{ rate(plan.statistics.record_rate) }} · 达标率 {{ rate(plan.statistics.goal_rate) }}</p>
            </div>
          </article>
        </section>
      </template>
      <PlanSheet v-if="menuPlan" :title="menuPlan.title" :busy="busy" @close="menuPlan = undefined">
        <div class="plan-stack">
          <button v-if="menuPlan.status === 'active' || menuPlan.status === 'upcoming'" class="secondary" :disabled="busy" @click="lifecycle(menuPlan, 'pause')">暂停</button>
          <button v-if="menuPlan.status === 'paused'" class="secondary" :disabled="busy" @click="lifecycle(menuPlan, 'resume')">恢复</button>
          <button class="secondary" :disabled="busy" @click="showPanel('edit', menuPlan); menuPlan = undefined">调整</button>
          <button v-if="menuPlan.status !== 'ended'" class="text-link" :disabled="busy" @click="lifecycle(menuPlan, 'end')">结束计划</button>
          <button v-else class="text-link" :disabled="busy" @click="lifecycle(menuPlan, 'archive')">归档</button>
          <p v-if="error" role="alert">{{ error }} <button v-if="recovery" class="text-link" @click="recovery()">重新加载</button></p>
        </div>
      </PlanSheet>
      <PlanSheet v-if="activeTask" :title="activeTask.title" :busy="busy" @close="openLog = null">
        <div class="plan-stack">
          <div v-if="sheetMode === 'quick'" class="plan-stack">
            <p class="muted">{{ formatted(logDate) }} · {{ activeTask.kind }}</p>
            <template v-if="modeFor(activeTask) === 'yes_no'">
              <button v-for="answer in [true,false]" :key="String(answer)" class="secondary" :disabled="busy" @click="saveLog(activeTask!, '完成', answer)">{{ answer ? '是' : '否' }}</button>
            </template>
            <button v-else v-for="state in statusOptions.slice(0,3)" :key="state" class="secondary" :disabled="busy" @click="saveLog(activeTask!, state)">{{ label(state) }}</button>
            <button class="text-link" :disabled="busy" @click="sheetMode = 'detail'">添加详情</button>
          </div>
          <template v-else>
            <p class="muted">{{ activeTask.kind }} · {{ frequencyLabel(activeTask.weekdays) }}{{ activeTask.target_amount ? ' · 目标 ≥ ' + activeTask.target_amount + (activeTask.target_unit || '') : '' }}</p>
            <p v-if="day > today" class="goal-meta">{{ formatted(day) }} 执行</p>
            <p v-if="activeTask.note" class="muted">{{ activeTask.note }}</p>
            <p v-if="activeTask.basis" class="muted">制定依据 · {{ activeTask.basis }}</p>
            <div v-if="!canManage && logFor(activeTask, logDate)" class="plan-stack">
              <b>{{ label(logFor(activeTask, logDate)?.state) }} · {{ logDate }}</b>
              <span v-if="logFor(activeTask, logDate)?.amount != null">{{ logFor(activeTask, logDate)?.amount }} {{ logFor(activeTask, logDate)?.unit }}</span>
              <span v-if="logFor(activeTask, logDate)?.systolic != null">{{ logFor(activeTask, logDate)?.systolic }}/{{ logFor(activeTask, logDate)?.diastolic }} mmHg</span>
              <span v-if="logFor(activeTask, logDate)?.answer != null">{{ logFor(activeTask, logDate)?.answer ? '是' : '否' }}</span>
              <span>{{ logFor(activeTask, logDate)?.note }}</span>
            </div>
            <form v-if="canManage && day <= today" class="plan-stack" @submit.prevent="saveLog(activeTask!)">
              <label>记录日期<input v-model="logDate" type="date" required :disabled="busy" :min="activeTask.start" :max="activeTask.end < today ? activeTask.end : today" @change="loadLog(activeTask!)"></label>
              <p v-if="!plannedOn(activeTask, logDate)" class="muted">该日期没有安排此任务。</p>
              <p v-else-if="logFor(activeTask, logDate)" class="goal-meta">正在编辑该日已有记录</p>
              <div class="plan-actions" role="group" aria-label="执行状态">
                <button type="button" v-for="state in modeFor(activeTask) === 'completion' ? statusOptions : ['完成','跳过']" :key="state" class="secondary" :aria-pressed="logForm.state === state" @click="logForm.state = state">{{ state === '完成' && modeFor(activeTask) !== 'completion' ? '填写记录' : label(state) }}</button>
              </div>
              <template v-if="logForm.state !== '跳过'">
                <div v-if="modeFor(activeTask) === 'yes_no'" class="plan-actions" role="group" aria-label="实际结果">
                  <button v-for="answer in [true,false]" :key="String(answer)" type="button" class="secondary" :aria-pressed="logForm.answer === answer" @click="logForm.answer = answer">{{ answer ? '是' : '否' }}</button>
                </div>
                <div v-if="modeFor(activeTask) === 'blood_pressure'" class="plan-fields">
                  <label>收缩压（mmHg）<input v-model.number="logForm.systolic" required type="number" min="1" max="999"></label>
                  <label>舒张压（mmHg）<input v-model.number="logForm.diastolic" required type="number" min="1" :max="(logForm.systolic || 1000) - 1"></label>
                </div>
                <label v-if="numberMode(modeFor(activeTask)) || modeFor(activeTask) === 'completion'">
                  {{ activeTask.target_unit ? '实际记录（' + activeTask.target_unit + '）' : '实际完成量' }}
                  <input v-model.number="logForm.amount" :required="numberMode(modeFor(activeTask))" type="number" min="0" max="1000000" :step="modeFor(activeTask) === 'count' ? 1 : 'any'">
                </label>
                <label v-if="modeFor(activeTask) === 'completion' && logForm.amount != null">单位<input v-model="logForm.unit" maxlength="24"></label>
              </template>
              <label>{{ modeFor(activeTask) === 'record' && activeTask.kind === '饮食' ? '饮食内容' : modeFor(activeTask) === 'record' ? '记录内容' : '备注或原因' }}
                <textarea v-model.trim="logForm.note" :required="modeFor(activeTask) === 'record' && logForm.state !== '跳过'" maxlength="500" rows="2"/>
              </label>
              <button class="primary" :disabled="busy || !plannedOn(activeTask,logDate) || (modeFor(activeTask) === 'yes_no' && logForm.state !== '跳过' && logForm.answer == null)">保存记录</button>
            </form>
            <template v-if="logFor(activeTask, logDate)">
              <button class="text-link" :disabled="busy" @click="history ? history = null : showHistory(activeTask!)">{{ history ? '收起修改历史' : '查看修改历史' }}</button>
              <ul v-if="history" class="plan-history"><li v-for="entry in history" :key="entry.revision">
                <b>第 {{ entry.revision }} 版 · {{ label(entry.state) }}</b><span>{{ displayTime(entry.updated_at) }}</span>
                <span v-if="entry.answer != null">{{ entry.answer ? '是' : '否' }}</span>
                <span v-if="entry.amount != null">{{ entry.amount }} {{ entry.unit }}</span>
                <span v-if="entry.systolic != null">{{ entry.systolic }}/{{ entry.diastolic }} mmHg</span><span>{{ entry.note }}</span>
              </li></ul>
            </template>
          </template>
          <p v-if="error" class="message error" role="alert">{{ error }} <button v-if="recovery" class="text-link" @click="recovery()">重试</button></p>
        </div>
      </PlanSheet>
    </template>
  </section>
</template>

<style scoped>
.plan-actions button[aria-pressed=true]{border:1px solid #476bd1;background:#eaf0ff;color:#1943a4}
.undo-toast{position:fixed;bottom:calc(80px + env(safe-area-inset-bottom));left:50%;transform:translateX(-50%);z-index:30;background:#fff;box-shadow:0 3px 18px #30265033;border-radius:12px;padding:2px 14px;white-space:nowrap}
.plan-center,.plan-stack,.plan-task{display:grid;gap:12px;min-width:0}
.plan-center{--plan-gap:12px;--plan-control:40px;--plan-radius:14px;--plan-muted:#615d79;--plan-title:17px;--plan-body:14px;font-size:var(--plan-body);padding-bottom:16px;overflow-wrap:anywhere}
.plan-center .card{margin:0;border-radius:var(--plan-radius);padding:var(--plan-gap);min-width:0}
.plan-center h2,.plan-center h3,.plan-center p{margin:0}
.plan-center h2{font-size:var(--plan-title)}
.plan-center h3{font-size:15px}
.plan-center label{display:grid;gap:5px;min-width:0}
.plan-center input,.plan-center select,.plan-center textarea{width:100%;min-width:0}
.plan-center .muted{color:var(--plan-muted)}
.plan-center button,.plan-center input:not([type=checkbox]):not([type=radio]),.plan-center select{min-height:var(--plan-control)}
.plan-tabs,.plan-heading,.plan-actions{display:flex;align-items:center;gap:8px;min-width:0}
.plan-tabs{border-radius:14px;padding:4px;background:#e4e4f7}
.plan-tabs button{flex:1;justify-content:center;border:0;background:transparent;color:#514d72}
.plan-tabs button[aria-current]{color:#205ce8;background:#fff;border-radius:10px;font-weight:700}
.plan-heading{justify-content:space-between}
.plan-heading>div{min-width:0}
.plan-actions{flex-wrap:wrap}
.plan-hero{display:grid;gap:8px;background:#f4f4ff}
.plan-hero p{margin-top:2px;color:#514d72;font-size:13px}
.plan-hero progress{width:100%;height:7px;accent-color:#5752ca}
.hero-rate{display:grid;text-align:right;color:#4c42bd}
.hero-rate strong{font-size:24px;line-height:1.15}
.hero-rate small{font-size:11px}
.plan-summary{display:flex;gap:8px;justify-content:space-between;flex-wrap:wrap;border-top:1px solid #e6e3f4;padding-top:8px}
.plan-summary span{display:grid;gap:2px;font-size:11px;color:#615d79}
.plan-summary b{color:#352e76;font-size:13px}
.goal-meta,.task-result,.due-hint{font-size:12px;color:#4f4990}
.due-hint{display:inline-flex;align-items:center;gap:3px}
.task-group summary{cursor:pointer;min-height:34px;line-height:34px;font-size:13px;color:#514d72}
.task-group summary small{margin-left:4px}
.task-list{display:grid;gap:6px}
.plan-center .compact-task{padding:7px 10px;gap:7px}
.task-main{display:flex;align-items:baseline;flex-wrap:wrap;gap:3px 8px}
.task-main h3{width:100%;font-size:14px}
.plan-center .task-title{display:block;min-height:0;color:inherit;border:0;background:none;padding:0;text-align:left;font-weight:inherit;overflow-wrap:anywhere}
.task-action{flex:none;padding:5px 10px;white-space:nowrap;font-size:12px;min-width:44px}
.plan-calendar{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:3px;text-align:center}
.plan-calendar button{position:relative;min-width:0;padding:2px;justify-content:center;border:0;background:#f4f3fb;border-radius:8px}
.plan-calendar button[aria-pressed=true]{background:#205ce8;color:white}
.plan-calendar button.outside{opacity:.58}
.calendar-weekday,.plan-empty{color:#666381}
.plan-calendar button span{position:absolute;bottom:3px;width:5px;height:5px;border-radius:50%}
.calendar-legend{display:flex;flex-wrap:wrap;gap:4px 10px;color:var(--plan-muted);font-size:11px}.calendar-legend span::before{content:'';display:inline-block;width:6px;height:6px;border-radius:50%;margin-right:3px}
.plan-calendar .done span,.calendar-legend .done::before{background:#21a06c}
.plan-calendar .recorded span,.calendar-legend .recorded::before{background:#7789ff}
.plan-calendar .pending span,.calendar-legend .pending::before{background:#e18322}
.plan-calendar .scheduled span,.calendar-legend .scheduled::before{background:#8e8da5}
.plan-fields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
.plan-back{justify-self:start}
.plan-detail-button{display:grid;gap:4px;justify-items:start;text-align:left;background:transparent;border:0;padding:0;color:inherit}
.plan-detail-button span,.plan-history span{display:block;color:#666381;font-size:13px}
.plan-history{display:grid;gap:8px;margin:0;padding-left:20px}
.plan-task form{padding:10px 0}
.plan-center h2 svg{vertical-align:text-bottom}
</style>
