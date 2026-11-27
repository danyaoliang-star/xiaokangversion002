<script setup lang="ts">
import { clinicalDay, planKinds } from '../health-overview'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import PlanScheduleFields from './PlanScheduleFields.vue'
import { ChevronLeft, ChevronRight, FileCheck2 } from 'lucide-vue-next'

type Counts = { total: number; scheduled: number; done: number; missed: number; blank: number; rate: number | null }
type Suggestion = { plan_id: number; text: string; basis?: Counts & { partial: number; skipped: number } }
type DraftItem = { input_mode?: string; target_amount?: number | null; target_unit?: string | null; adjust_existing?: boolean; weekdays: number | null; reminder_time: string | null; suggestion?: Suggestion | null; source_plan_id: number; title: string; kind: string; note: string; start: string; end: string }
type Draft = { id: number; week: string; state: string; revision: number; items: DraftItem[]; stale?: boolean; confirmed_plan_ids: number[] }
type PlanRow = Counts & { id: number; title: string; kind: string; start: string; end: string; logs: { id: number; day: string; state: string }[] }
type Execution = Counts & { partial: number; skipped: number; progress: number | null; recorded: number; record_rate: number | null; goal_rate: number | null; goal_met: number; goal_assessed: number }
type Weekly = { explicit_missed: number; task_count: number; streak: number; record_rate_change: number | null; execution: Execution; daily: (Execution & { day: string })[]; categories: (Execution & { kind: string })[]; reasons: { plan_id: number; title: string; day: string; state: string; note: string | null }[]; week: string; end: string; through: string | null; source_hash: string; totals: Counts; plans: PlanRow[]; draft: Draft | null; ai: { stale: boolean; model: string; suggestions: Suggestion[] } | null }
const props = defineProps<{ memberId: number; canWrite: boolean; canRead?: boolean; canSupervise: boolean; request: (path: string, options?: RequestInit) => Promise<any>; refreshKey?: number }>()
const emit = defineEmits<{ changed: [] }>()
function iso(day: Date) {
  return [day.getFullYear(), String(day.getMonth() + 1).padStart(2, '0'), String(day.getDate()).padStart(2, '0')].join('-')
}
const now = new Date(clinicalDay() + 'T12:00:00')
now.setDate(now.getDate() - (now.getDay() + 6) % 7)
const week = ref(iso(now))
const report = ref<Weekly | null>(null)
const draft = ref<Draft | null>(null)
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const model = ref<{ configured: boolean; model: string | null; memory_destination: string | null } | null>(null)
const consent = ref(false)
const useIndicators = ref(false)
const selectedPlan = ref<number | null>(null)
const evidence = computed(() => report.value?.plans.find(plan => plan.id === selectedPlan.value))
let version = 0
let poll: ReturnType<typeof setInterval> | undefined

function shiftWeek(days: number) {
  const day = new Date(week.value + 'T12:00:00')
  day.setDate(day.getDate() + days)
  week.value = iso(day)
}
function assign(result: Weekly) {
  report.value = result
  draft.value = result.draft ? JSON.parse(JSON.stringify(result.draft)) : null
}
async function load(background = false) {
  const requestId = ++version
  if (!background || !props.canSupervise) {
    report.value = null
    draft.value = null
    selectedPlan.value = null
    error.value = ''
    notice.value = ''
    consent.value = false
    useIndicators.value = false
  }
  if (!props.canSupervise) { loading.value = false; return }
  loading.value = true
  try {
    const [data, service] = await Promise.all([
      props.request(`/members/${props.memberId}/plan-weekly?week=${week.value}`),
      props.request('/assistant/status').catch(() => null),
    ])
    if (requestId !== version) return
    const editingDraft = background && draft.value?.state === 'draft' && data.draft?.state === 'draft' && draft.value.id === data.draft.id
    if (editingDraft) {
      if (report.value?.source_hash !== data.source_hash || draft.value!.revision !== data.draft.revision) {
        draft.value!.stale = true
      }
      report.value = data
    } else assign(data)
    model.value = service
    error.value = ''
  } catch (cause) {
    if (requestId === version) {
      report.value = null; draft.value = null; model.value = null; consent.value = false
      error.value = (cause as Error).message
    }
  } finally {
    if (requestId === version) loading.value = false
  }
}
async function run(task: (base: string, current: () => boolean) => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  const activeVersion = version
  try { await task(`/members/${props.memberId}/plan-weekly`, () => activeVersion === version) }
  catch (cause) {
    if (activeVersion === version) {
      if ([401, 403, 404].includes((cause as Error & { status?: number }).status || 0)) {
        report.value = null; draft.value = null; consent.value = false
      }
      error.value = (cause as Error).message
    }
  }
  finally { busy.value = false }
}
async function organize() {
  if (!consent.value) return
  await run(async (base, current) => {
    const result = await props.request(base + '/ai', { method: 'POST', body: JSON.stringify({ week: week.value, consent: consent.value, use_indicators: !!props.canRead && useIndicators.value, destination: model.value?.memory_destination }) })
    if (current()) {
      const editing = draft.value?.state === 'draft' ? draft.value : null
      assign(result)
      if (editing && result.draft?.id === editing.id && result.draft.state === 'draft') draft.value = editing
      notice.value = '小康已整理执行建议'
    }
  })
}
async function makeDraft() {
  await run(async (base, current) => {
    const result = await props.request(base + '/drafts', { method: 'POST', body: JSON.stringify({ week: week.value, adjust_existing: true, regenerate_revision: draft.value?.revision }) })
    if (current()) draft.value = result
  })
}
async function confirmDraft() {
  const active = draft.value
  if (!active) return
  await run(async (base, current) => {
    const items = active.items.map(item => ({ ...item, target_amount: Number(item.target_amount) || null,
      reminder_time: item.reminder_time || null }))
    const result = await props.request(base + `/drafts/${active.id}/confirm`, {
      method: 'POST', body: JSON.stringify({ revision: active.revision, items }),
    })
    if (current()) {
      draft.value = result
      notice.value = '下周计划已确认生效'
      emit('changed')
    }
  })
}
function rate(value: number | null) {
  return value == null ? '暂无数据' : value + '%'
}
function refresh() { if (!busy.value && !loading.value) void load(true) }
watch(() => [props.memberId, props.canSupervise, week.value], () => load(), { immediate: true })
watch(() => props.refreshKey, refresh)
onMounted(() => {
  window.addEventListener('focus', refresh)
  poll = setInterval(refresh, 30000)
})
onUnmounted(() => {
  version++
  clearInterval(poll)
  window.removeEventListener('focus', refresh)
})
</script>

<template>
  <section v-if="canSupervise" class="card weekly-report" aria-label="计划周报">
    <header class="weekly-heading"><div><h2>一周执行回顾</h2><p class="muted">按计划日期与实际打卡整理</p></div><FileCheck2 :size="22" /></header>
    <div class="weekly-picker">
      <button class="secondary" aria-label="上一周" :disabled="busy || loading" @click="shiftWeek(-7)"><ChevronLeft :size="17" /></button>
      <span>{{ week }} 至 {{ report?.end || '周日' }}</span>
      <button class="secondary" aria-label="下一周" :disabled="busy || loading" @click="shiftWeek(7)"><ChevronRight :size="17" /></button>
    </div>
    <p v-if="loading" class="muted" role="status">正在整理周报…</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="notice" class="success weekly-feedback" role="status">{{ notice }}</p>
    <button v-if="error && !report && !loading" class="secondary" @click="load()">重新读取</button>
    <template v-if="report">
      <p class="muted">{{ report.through ? '统计截至 ' + report.through : '本周尚未开始' }}，共 {{ report.task_count }} 项任务，安排 {{ report.totals.scheduled }} 次。</p>
      <div class="weekly-counts">
        <span><b>{{ report.totals.done }}</b>完成</span>
        <span><b>{{ report.execution.partial }}</b>部分完成</span>
        <span><b>{{ report.explicit_missed }}</b>明确未完成</span>
        <span><b>{{ report.execution.skipped }}</b>跳过</span>
        <span><b>{{ report.totals.blank }}</b>未填</span>
        <span><b>{{ rate(report.execution.record_rate) }}</b>记录率</span>
        <span><b>{{ rate(report.execution.goal_rate) }}</b>达标率</span>
      </div>
      <p class="muted">到期 {{ report.totals.total }} 次，已记录 {{ report.execution.recorded }} 次，有判定依据的 {{ report.execution.goal_assessed }} 次中，{{ report.execution.goal_met }} 次达标。</p>
      <p class="muted">连续记录 {{ report.streak }} 天 · 记录率较上周同期 {{ report.record_rate_change == null ? '暂无数据' : (report.record_rate_change > 0 ? '+' : '') + report.record_rate_change + ' 个百分点' }}</p>
      <p v-if="report.totals.total" class="weekly-summary">
        {{ report.totals.blank ? '本周还有到期任务待补录。' : '本周所有到期任务均有执行记录。' }}
        {{ report.execution.partial || report.execution.missed || report.execution.skipped ? '可查看执行原因，再调整下周计划。' : '' }}
      </p>
      <section v-if="report.totals.scheduled" class="weekly-details">
        <h3>每日记录趋势</h3>
        <div class="weekly-days">
          <div v-for="entry in report.daily" :key="entry.day" :aria-label="entry.day + ' ' + entry.recorded + '/' + entry.total">
            <small>{{ entry.day.slice(5) }}</small>
            <progress v-if="entry.total" :value="entry.recorded" :max="entry.total" :aria-label="entry.day + ' 记录次数'" />
            <span>{{ entry.total ? entry.recorded + '/' + entry.total : entry.scheduled ? '待执行' : '—' }}</span>
          </div>
        </div>
        <details>
          <summary>按任务类别查看</summary>
          <ul><li v-for="row in report.categories" :key="row.kind">{{ row.kind }} · 完成 {{ row.done }}/{{ row.total }} · 部分 {{ row.partial }} · 未完成 {{ row.missed }} · 跳过 {{ row.skipped }} · 未填 {{ row.blank }}</li></ul>
        </details>
        <details v-if="report.reasons.length">
          <summary>执行原因和备注</summary>
          <ul><li v-for="row in report.reasons" :key="row.plan_id + row.day">{{ row.day }} · {{ row.title }} · {{ row.state }} · {{ row.note || '未填写原因' }}</li></ul>
        </details>
      </section>
      <div class="weekly-plans">
        <button v-for="plan in report.plans" :key="plan.id" class="weekly-plan" @click="selectedPlan = selectedPlan === plan.id ? null : plan.id">
          <span><b>{{ plan.title }}</b><small>计划 #{{ plan.id }} · {{ plan.kind }}</small></span>
          <span>{{ plan.done }}/{{ plan.total }} 次完成<ChevronRight :size="16" /></span>
        </button>
      </div>
      <section v-if="evidence" class="weekly-evidence">
        <h3>{{ evidence.title }}的记录来源</h3>
        <p class="muted">{{ evidence.start }} 至 {{ evidence.end }} · 计划 #{{ evidence.id }}</p>
        <ul v-if="evidence.logs.length"><li v-for="log in evidence.logs" :key="log.id">{{ log.day }} · {{ log.state }} · 打卡 #{{ log.id }}</li></ul>
        <p v-else class="muted">截至统计日期，暂无打卡记录。</p>
      </section>
      <p v-if="!report.plans.length" class="muted">这一周没有安排计划。</p>
      <details v-if="report.plans.length && report.totals.total" class="weekly-ai">
        <summary>小康执行建议</summary>
        <p v-if="report.ai?.stale" class="muted">打卡已变化，请重新整理建议。</p>
        <div v-if="report.ai && !report.ai.stale" class="weekly-suggestions">
          <p v-for="suggestion in report.ai.suggestions" :key="suggestion.plan_id"><b>{{ report.plans.find(plan => plan.id === suggestion.plan_id)?.title }}</b> · {{ suggestion.text }}<small v-if="suggestion.basis">已完成 {{ suggestion.basis.done }}/{{ suggestion.basis.total }} · 部分完成 {{ suggestion.basis.partial }} · 明确未完成 {{ suggestion.basis.missed }} · 跳过 {{ suggestion.basis.skipped }} · 未填 {{ suggestion.basis.blank }}</small></p>
        </div>
        <template v-if="model?.configured">
          <p class="muted">整理时将本周计划标题、分类、执行统计，以及生活习惯任务的目标与排期发送给 {{ model.model }}（{{ model.memory_destination }}）。</p>
          <label v-if="canRead" class="weekly-consent"><input v-model="useIndicators" type="checkbox" :disabled="busy"> 同时参考本周最近 7 条手动指标（日期、数值和单位）</label>
          <label class="weekly-consent"><input v-model="consent" type="checkbox" :disabled="busy">允许发送本周计划与统计</label>
          <button class="secondary" :disabled="busy || !consent" @click="organize">{{ busy ? '正在处理…' : '小康分析本周表现' }}</button>
        </template>
        <p v-else class="muted">模型服务尚未配置，可查看上方执行回顾。</p>
      </details>
      <div v-if="canWrite" class="weekly-draft">
        <template v-if="draft">
          <h3>{{ draft.week }} 起的下周计划</h3>
          <template v-if="draft.state === 'confirmed'"><p>已确认 {{ draft.confirmed_plan_ids.length }} 项计划，可在计划列表中打卡。</p></template>
          <form v-else @submit.prevent="confirmDraft">
            <p class="muted">可调整下周的频率、时间和目标。确认后生效。</p>
            <p v-if="draft.stale" class="muted">本周记录已更新，请结合最新回顾核对草稿。</p>
            <fieldset v-for="(item, index) in draft.items" :key="item.source_plan_id" :disabled="busy">
              <legend>来源计划 #{{ item.source_plan_id }}</legend>
              <p v-if="item.suggestion" class="muted">小康建议 · {{ item.suggestion.text }}</p>
              <label>计划名称<input v-model="item.title" required maxlength="100"></label>
              <div class="weekly-fields"><label>分类<select v-model="item.kind"><option v-for="kind in planKinds" :key="kind">{{ kind }}</option></select></label><label>开始日期<input v-model="item.start" type="date" required :min="draft.week" :max="item.end"></label><label>结束日期<input v-model="item.end" type="date" required :min="item.start"></label></div>
              <PlanScheduleFields v-model:weekdays="item.weekdays" v-model:reminder="item.reminder_time" :disabled="busy" />
              <p v-if="item.adjust_existing" class="muted">本项仅调整下周安排，此前的记录和之后的排期均保留。</p>
              <label v-if="['number','count'].includes(item.input_mode || '')">目标下限（{{ item.target_unit || '次数' }}）<input v-model.number="item.target_amount" type="number" min="0.01" max="1000000" :step="item.input_mode === 'count' ? 1 : 'any'"></label>
              <label>执行说明<textarea v-model="item.note" maxlength="500" rows="2"></textarea></label>
              <button v-if="draft.items.length > 1" type="button" class="text-link" @click="draft.items.splice(index, 1)">移除此项</button>
            </fieldset>
            <button type="button" class="text-link" :disabled="busy" @click="makeDraft">按最新回顾重新生成草稿</button>
            <button class="primary" :disabled="busy || !draft.items.length">{{ busy ? '正在处理…' : '确认并启用下周计划' }}</button>
          </form>
        </template>
        <button v-else class="secondary" :disabled="busy || !report.plans.length" @click="makeDraft">根据本周表现调整下周计划</button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.weekly-report { padding: 22px; margin: 0 0 22px; }
.weekly-heading, .weekly-picker, .weekly-plan, .weekly-plan > span:last-child { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.weekly-heading p { margin-bottom: 0; }
.weekly-picker { margin: 18px 0; font-size: 12px; }
.weekly-picker button { padding: 7px; }
.weekly-counts { display: grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap: 10px; margin: 16px 0; }
.weekly-counts span { font-size: 11px; color: #494564; }
.weekly-counts b { display: block; font-size: 22px; color: #17123f; margin-bottom: 4px; }
.weekly-plan { width: 100%; text-align: left; padding: 14px 0; background: white; border-top: 1px solid #e5e8ef; border-radius: 0; font-size: 12px; }
.weekly-plan > span:first-child { min-width: 0; flex: 1; }
.weekly-plan b { overflow-wrap: anywhere; }
.weekly-plan small, .weekly-suggestions small { display: block; margin-top: 5px; }
.weekly-plan > span:last-child { flex-shrink: 0; }
.weekly-evidence { padding: 15px; background: #f5f5fc; border-radius: 10px; margin-top: 8px; }
.weekly-evidence ul { padding-left: 18px; font-size: 12px; line-height: 2; }
.weekly-ai, .weekly-draft { margin-top: 18px; padding-top: 18px; border-top: 1px solid #e5e8ef; }
.weekly-ai summary { cursor: pointer; margin-bottom: 12px; font-weight: 600; }
.weekly-consent { flex-direction: row; align-items: flex-start; margin: 15px 0; }
.weekly-consent input { width: auto; }
.weekly-suggestions p { padding: 12px; background: #f5f5fc; border-radius: 8px; font-size: 12px; }
.weekly-draft form { display: grid; gap: 14px; }
.weekly-draft fieldset { min-width: 0; border: 1px solid #d8dfee; border-radius: 9px; padding: 14px; display: grid; gap: 12px; }
.weekly-draft legend { font-size: 11px; padding: 0 5px; color: #494564; }
.weekly-fields { display: grid; grid-template-columns: 1fr; gap: 12px; }
.weekly-feedback { padding: 12px; border-radius: 8px; }
.weekly-summary{color:#514d72}
.weekly-details{display:grid;gap:10px;margin:14px 0}
.weekly-days{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:4px}
.weekly-days div{display:grid;align-content:start;gap:4px;text-align:center;font-size:11px}
.weekly-days progress{width:100%;height:8px;accent-color:#205ce8}
.weekly-details ul{margin:8px 0;padding-left:18px;font-size:13px}
.weekly-fields input,.weekly-fields select{width:100%;min-width:0}
</style>
