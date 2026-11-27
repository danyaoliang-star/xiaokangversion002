<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { reportTitle } from '../report-labels'
import { frequencyLabel, planModeLabels, type PlanMode } from '../health-overview'
import PlanScheduleFields from './PlanScheduleFields.vue'

type Report = Parameters<typeof reportTitle>[0] & { id: number; confirmed_count: number }
type Evidence = { id: number; name: string; value: number; unit: string; date: string; report_id: number | null }
type Task = { id: string; title: string; kind: string; note: string; basis: string; evidence: number[]; start: string; end: string; included: boolean; input_mode: PlanMode; target_amount?: number | null; target_unit?: string | null; custom_kind?: string; weekdays: number | null; reminder_time: string | null }
type Draft = { id: number; state: string; model: string | null; goal: string; tasks: Task[]; evidence: Evidence[]; plan_ids: number[] }
const props = defineProps<{
  memberId: number; today: string; request: (path: string, options?: RequestInit) => Promise<any>
}>()
const emit = defineEmits<{ changed: [] }>()
const steps = ['健康目标', '健康资料', '活动能力与偏好', '计划草稿']
const goals = ['饮食习惯', '日常活动', '健康记录', '作息规律']
const goalNotes = ['从一餐搭配、蔬菜或饮水开始', '按现有能力安排日常活动', '保留测量和执行记录，便于回顾', '了解睡眠时间和日常作息']
const cycle = ref(7)
const weeklyDays = ref(7)
const minutes = ref<number | null>(null)
const intensity = ref('light')
const lastModel = ref(false)
const index = ref(0)
const goal = ref(goals[0])
const useArchive = ref(false)
const useExisting = ref(false)
const reportIds = ref<number[]>([])
const ability = ref('unsure')
const restriction = ref('')
const preference = ref('flexible')
const consent = ref(false)
watch([goal, useArchive, useExisting, reportIds], () => { consent.value = false }, { deep: true })
const context = ref<{ manual_available: boolean; plans_available: boolean; reports: Report[]; service: { configured: boolean; memory_destination: string | null } }>()
const draft = ref<Draft>()
const busy = ref(false)
const error = ref('')
const confirmed = ref(false)
const base = computed(() => '/members/' + props.memberId)
let lastRequest = ''
let requestKey = ''
function key() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
}
async function run(work: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try { await work() }
  catch (cause) { error.value = (cause as Error).message }
  finally { busy.value = false }
}
const load = () => run(async () => {
  context.value = await props.request(base.value + '/plan-wizard/sources')
})
onMounted(load)
const availableReports = computed(() => context.value?.reports || [])
function generate(useModel: boolean) {
  if ((goal.value === '日常活动' && !restriction.value) || (useModel && (!consent.value || !context.value?.service.configured))) return
  if (!Number.isInteger(weeklyDays.value) || weeklyDays.value < 1 || weeklyDays.value > 7 ||
      (typeof minutes.value === 'number' && (!Number.isInteger(minutes.value) || minutes.value < 1 || minutes.value > 180))) {
    error.value = '每周可执行 1 至 7 天，每日时间可填 1 至 180 分钟'
    return
  }
  void run(async () => {
    const activity = goal.value === '日常活动'
    const payload = {
      goal: goal.value, use_archive: useArchive.value, use_existing: useExisting.value, report_ids: [...reportIds.value].sort((a, b) => a - b),
      ability: activity ? ability.value : 'unsure', restricted: !activity || restriction.value !== 'none', preference: preference.value,
      cycle_days: cycle.value, weekly_days: weeklyDays.value, daily_minutes: Number(minutes.value) || null, intensity: activity ? intensity.value : 'light',
      use_model: useModel, destination: useModel ? context.value?.service.memory_destination : '',
    }
    const request = JSON.stringify(payload)
    if (request !== lastRequest) { lastRequest = request; requestKey = key() }
    const result: Draft = await props.request(base.value + '/plan-wizard/drafts', {
      method: 'POST', body: JSON.stringify({ ...payload, request_key: requestKey }),
    })
    lastModel.value = useModel
    confirmed.value = false
    draft.value = { ...result, tasks: result.tasks.map(task => ({ ...task, included: true })) }
    index.value = 3
  })
}
function addCustom() {
  const first = draft.value?.tasks[0]
  if (!draft.value || draft.value.tasks.length >= 8) return
  draft.value.tasks.push({ id: 'custom_' + key(), included: true, title: '', kind: '健康记录', custom_kind: '健康记录',
    basis: '自行添加的任务', note: '', evidence: [], input_mode: 'completion', weekdays: first?.weekdays ?? null,
    reminder_time: null, start: first?.start || props.today, end: first?.end || props.today })
}
function regenerate() {
  lastRequest = ''
  generate(lastModel.value)
}
function confirmDraft() {
  const value = draft.value
  if (!value || !confirmed.value) return
  void run(async () => {
    const items = value.tasks.filter(task => task.included).map(({ id, start, end, title, note, weekdays, reminder_time, target_amount, custom_kind }) =>
      ({ id, start, end, title, note, weekdays, custom_kind, target_amount: Number(target_amount) || null, reminder_time: reminder_time || null }))
    draft.value = await props.request(base.value + '/plan-wizard/drafts/' + value.id + '/confirm', {
      method: 'POST', body: JSON.stringify({ items }),
    })
    emit('changed')
  })
}
function goBack() {
  if (busy.value) return
  error.value = ''
  if (index.value === 3) { requestKey = ''; lastRequest = ''; confirmed.value = false }
  index.value--
}
</script>

<template>
  <section class="card wizard" aria-label="小康计划向导">
    <header><h2>小康计划向导</h2><p class="muted">第 {{ index + 1 }} 步，共 {{ steps.length }} 步 · {{ steps[index] }}</p></header>
    <p v-if="error" class="message error" role="alert">{{ error }}</p>
    <p v-if="busy && index < 2" role="status" class="muted">正在读取可用资料…</p>
    <template v-if="index === 0">
      <fieldset><legend>你想先改善什么？</legend>
        <label v-for="(item,i) in goals" :key="item" class="source-card">
          <input v-model="goal" type="radio" :value="item" name="goal"><span><b>{{ item }}</b><small>{{ goalNotes[i] }}</small></span>
        </label>
      </fieldset>
      <button class="primary" @click="index++">选择健康资料</button>
    </template>
    <template v-else-if="index === 1">
      <template v-if="context">
        <label class="source-card"><input v-model="useArchive" type="checkbox" :disabled="!context.manual_available"><span><b>最近的手动健康记录</b><small>{{ context.manual_available ? '可选 · 参考最近录入的相关指标' : '暂无手动记录，可跳过' }}</small></span></label>
        <label class="source-card"><input v-model="useExisting" type="checkbox" :disabled="!context.plans_available"><span><b>当前和已排期的计划</b><small>{{ context.plans_available ? '可选 · 参考已有安排，减少重复任务' : '暂无有效计划，可跳过' }}</small></span></label>
        <h3>已确认体检报告</h3>
        <p v-if="!availableReports.length" class="muted">暂无可选报告。可以根据健康目标继续。</p>
        <label v-for="report in availableReports" :key="report.id" class="wizard-check">
          <input v-model="reportIds" type="checkbox" :value="report.id" :disabled="reportIds.length >= 3 && !reportIds.includes(report.id)">
          {{ reportTitle(report) }} · {{ report.confirmed_count }} 项
        </label>
        <button class="primary" @click="index++">填写执行偏好</button>
      </template>
      <template v-else-if="!busy">
        <button class="secondary" @click="load">重试加载</button>
      </template>
    </template>
    <template v-else-if="index === 2">
      <template v-if="goal === '日常活动'"><label>目前活动能力<select v-model="ability" :disabled="busy"><option value="unsure">不确定</option><option value="comfortable">可以舒适完成日常活动</option><option value="limited">活动能力受限</option></select></label>
      <label>活动限制或近期不适<select v-model="restriction" :disabled="busy"><option value="" disabled>请选择</option><option value="none">无已知限制或近期不适</option><option value="yes">有医生限制或近期不适</option><option value="unsure">不确定</option></select></label>
      <label>强度偏好<select v-model="intensity"><option value="light">轻松执行</option><option value="usual">维持日常节奏</option></select></label></template>
      <label>执行周期<select v-model.number="cycle"><option v-for="n in [7,14,28]" :key="n" :value="n">{{ n }} 天</option></select></label>
      <div class="wizard-dates"><label>每周可执行天数<input v-model.number="weeklyDays" type="number" min="1" max="7"></label>
      <label>每日可投入时间（分钟）<input v-model.number="minutes" type="number" min="1" max="180" placeholder="选填"></label></div>
      <label>偏好执行时段<select v-model="preference" :disabled="busy"><option value="flexible">灵活安排</option><option value="morning">早上</option><option value="evening">晚上</option></select></label>
      <template v-if="context?.service.configured">
        <p class="muted">AI 会使用你勾选的健康指标和计划，以及目标、活动能力、限制和偏好。服务地址 {{ context.service.memory_destination }}</p>
        <label class="wizard-check"><input v-model="consent" type="checkbox" :disabled="busy"> 同意发送以上资料以生成草稿</label>
        <button class="primary" :disabled="busy || !consent || (goal === '日常活动' && !restriction)" @click="generate(true)">{{ busy ? '正在生成…' : error ? '重试生成 AI 草稿' : '生成 AI 草稿' }}</button>
      </template>
      <p v-else class="muted">模型服务未配置，可根据目标和活动限制生成本地草稿。</p>
      <button class="secondary" :disabled="busy || (goal === '日常活动' && !restriction)" @click="generate(false)">使用本地建议</button>
    </template>
    <template v-else-if="draft">
      <p v-if="draft.state === 'confirmed'" class="message success" role="status">已创建 {{ draft.plan_ids.length }} 项计划，可返回今日或我的计划查看。</p>
      <form v-else class="wizard" @submit.prevent="confirmDraft">
        <h3>{{ draft.model ? 'AI 计划草稿预览' : '本地计划草稿预览' }}</h3>
        <p>{{ draft.goal }} · {{ cycle }} 天</p>
        <small class="muted">生活方式建议仅供日常安排。涉及用药和治疗请遵循医生指导。</small>
        <fieldset v-for="task in draft.tasks" :key="task.id">
          <legend>{{ task.title || '自定义任务' }}</legend>
          <small>{{ frequencyLabel(task.weekdays) }} · {{ task.target_amount ? '目标 ≥ ' + task.target_amount + (task.target_unit || '') : task.input_mode === 'yes_no' ? '目标为「是」' : '按实际情况记录' }}</small>
          <label class="wizard-check"><input v-model="task.included" type="checkbox" :disabled="busy"> 加入计划</label>
          <p class="muted">{{ task.basis }}<span v-if="task.input_mode"> · {{ planModeLabels[task.input_mode] }}</span></p>
          <template v-if="task.included">
            <label>计划名称<input v-model.trim="task.title" required maxlength="100" :disabled="busy"></label>
            <label v-if="task.input_mode === 'number' || task.input_mode === 'count'">目标下限（{{ task.target_unit || '次数' }}，选填）<input v-model.number="task.target_amount" type="number" min="0.01" :step="task.input_mode === 'count' ? 1 : 'any'" max="1000000"></label>
            <label>执行说明<textarea v-model="task.note" maxlength="500" rows="2" :disabled="busy" /></label>
            <PlanScheduleFields v-model:weekdays="task.weekdays" v-model:reminder="task.reminder_time" :disabled="busy" />
          </template>
          <ul v-if="task.evidence.length">
            <li v-for="row in draft.evidence.filter(item => task.evidence.includes(item.id))" :key="row.id">
              {{ row.date }} · {{ row.name }} {{ row.value }} {{ row.unit }}
            </li>
          </ul>
          <div v-if="task.included" class="wizard-dates">
            <label>开始<input v-model="task.start" required type="date" :min="today" :disabled="busy"></label>
            <label>结束<input v-model="task.end" required type="date" :min="task.start" :disabled="busy"></label>
          </div>
          <button type="button" class="text-link" :disabled="busy" @click="draft.tasks.splice(draft.tasks.indexOf(task),1)">删除任务</button>
        </fieldset>
        <button type="button" class="secondary" :disabled="busy || draft.tasks.length >= 8" @click="addCustom">添加自定义任务</button>
        <button type="button" class="text-link" :disabled="busy" @click="regenerate">重新生成草稿</button>
        <label class="wizard-check"><input v-model="confirmed" type="checkbox" :disabled="busy"> 我已核对任务和执行日期</label>
        <button class="primary" :disabled="busy || !confirmed || !draft.tasks.some(task => task.included)">{{ busy ? '正在创建…' : '确认并创建计划' }}</button>
      </form>
    </template>
    <button v-if="index > 0 && draft?.state !== 'confirmed'" class="text-link" :disabled="busy" @click="goBack">上一步</button>
  </section>
</template>

<style scoped>
.wizard,.wizard fieldset{display:grid;gap:12px;min-width:0}
.wizard h2,.wizard h3,.wizard p,.wizard ul{margin:0}
.wizard fieldset{margin:0;padding:12px;border:1px solid #e3e2f2;border-radius:12px}
.wizard legend{font-weight:700;padding:0 4px}
.wizard label{display:grid;gap:6px;min-width:0}
.wizard .wizard-check{display:flex;align-items:center;gap:10px;min-height:36px}
.wizard .wizard-check input{width:18px;height:18px;flex:none}
.wizard input:not([type=checkbox]),.wizard select{width:100%;min-width:0}
.wizard .source-card{display:flex;align-items:center;gap:12px;padding:10px;border:1px solid #dfdded;border-radius:12px}.wizard .source-card:has(input:checked){background:#f2f4ff;border-color:#617ad9}.wizard .source-card input{width:18px;height:18px;flex:none}.source-card small{display:block;color:#67617d;margin-top:3px}
.wizard-dates{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
</style>
