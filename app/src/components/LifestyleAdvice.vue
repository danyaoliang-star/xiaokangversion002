<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { Sparkles, FileText } from 'lucide-vue-next'
import { reportTitle } from '../report-labels'
import type { MedicalReport } from './MedicalFolder.vue'

type Evidence = { id: number; report_id: number; name: string; value: number; unit: string; ref_low: number | null; ref_high: number | null; measured_at: string }
type Action = { id: string; title: string; kind: string; reduce: string; alternative: string; note: string; evidence_ids: number[]; basis: string; reference: string }
type Advice = { id: number; state: string; mode: string; model: string | null; actions: Action[]; warnings: string[]; evidence: Evidence[]; plan_ids: number[] }
type Context = { reports: (MedicalReport & { confirmed_count: number })[]; memories: { id: number; category: string; content: string; model_allowed: boolean }[]; today: string; service: { configured: boolean; model: string; memory_destination: string } }
const props = defineProps<{ memberId: number; canRead: boolean; canWrite: boolean; canSupervise: boolean; request: (path: string, options?: RequestInit) => Promise<any> }>()
const emit = defineEmits<{ changed: []; reports: [] }>()
const context = ref<Context | null>(null)
const reportIds = ref<number[]>([])
const readiness = ref('unsure')
const specialCare = ref(false)
const useModel = ref(false)
const advice = ref<Advice | null>(null)
const selectedActions = ref<string[]>([])
const start = ref('')
const checked = ref(false)
const busy = ref(false)
const error = ref('')
const loading = ref(true)
const notice = ref('')
let alive = true
let generationInputs = ''
const currentInputs = computed(() => JSON.stringify([reportIds.value, readiness.value, specialCare.value, useModel.value]))
const changedInputs = computed(() => advice.value && generationInputs !== currentInputs.value)
function sourceText(id: number) {
  const row = advice.value?.evidence.find(item => item.id === id)
  if (!row) return ''
  const range = row.ref_low !== null || row.ref_high !== null ? `，报告参考 ${row.ref_low ?? '未列下限'} 至 ${row.ref_high ?? '未列上限'}` : ''
  return `${row.measured_at.slice(0, 10)} · ${row.name} ${row.value} ${row.unit}${range} · 记录 #${row.id}`
}
async function load() {
  if (!props.canRead) { loading.value = false; return }
  try {
    const result: Context = await props.request(`/members/${props.memberId}/lifestyle`)
    if (!alive) return
    context.value = result
    start.value = result.today
    const first = result.reports.find(row => row.confirmed_count > 0)
    reportIds.value = first ? [first.id] : []
  } catch (cause) { if (alive) error.value = (cause as Error).message }
  finally { if (alive) loading.value = false }
}
async function generate() {
  if (busy.value || !props.canWrite) return
  busy.value = true; error.value = ''; notice.value = ''
  const inputs = currentInputs.value
  try {
    const result = await props.request(`/members/${props.memberId}/lifestyle`, { method: 'POST', body: JSON.stringify({
      report_ids: reportIds.value, readiness: readiness.value, special_care: specialCare.value,
      use_model: useModel.value, destination: useModel.value ? context.value?.service.memory_destination : '',
    }) })
    if (!alive) return
    advice.value = result; selectedActions.value = result.actions.map((item: Action) => item.id)
    generationInputs = inputs; checked.value = false
  } catch (cause) { if (alive) error.value = (cause as Error).message }
  finally { if (alive) busy.value = false }
}
async function confirm() {
  if (busy.value || !checked.value || changedInputs.value) return
  busy.value = true; error.value = ''
  try {
    const result = await props.request(`/members/${props.memberId}/lifestyle/${advice.value!.id}/confirm`, {
      method: 'POST', body: JSON.stringify({ action_ids: selectedActions.value, start: start.value }),
    })
    if (!alive) return
    advice.value = result
    notice.value = `已启用 ${result.plan_ids.length} 项七天计划，可在下方打卡`
    emit('changed')
  } catch (cause) { if (alive) error.value = (cause as Error).message }
  finally { if (alive) busy.value = false }
}
onMounted(load)
onUnmounted(() => { alive = false })
</script>

<template>
  <section v-if="canRead" class="card lifestyle-advice">
    <header><Sparkles :size="22" /><div><h2>让小康帮我安排生活计划</h2><p class="muted">从体检指标找到饮食重点，选几个能做到的小目标</p></div></header>
    <p v-if="loading" role="status">正在读取报告与健康记忆…</p>
    <template v-if="context">
      <fieldset :disabled="busy"><legend>选择体检报告，最多三份</legend>
        <label v-for="report in context.reports" :key="report.id" class="advice-report"><input v-model="reportIds" type="checkbox" :value="report.id" :disabled="!report.confirmed_count"><FileText :size="18" /><span><b>{{ reportTitle(report) }}</b><small>{{ report.report_date || '日期待确认' }} · {{ report.confirmed_count ? report.confirmed_count + ' 项已入档指标' : '请先校对入档' }}</small></span></label>
        <p v-if="!context.reports.length" class="muted">上传并校对一份体检报告后，就可以生成建议。</p>
        <button type="button" class="text-link" @click="emit('reports')">去病历夹上传或校对报告</button>
      </fieldset>
      <details class="advice-memories"><summary>核对过敏、用药与健康限制（{{ context.memories.length }} 条记忆）</summary><p v-for="memory in context.memories" :key="memory.id"><b>{{ memory.category }}</b> · {{ memory.content }}<small>{{ memory.model_allowed ? '已允许当前模型使用' : '本地核对' }}</small></p><p v-if="!context.memories.length" class="muted">尚未保存健康记忆，请结合自身情况选择建议。</p></details>
      <fieldset :disabled="busy"><legend>当前活动情况</legend>
        <label>日常步行能力<select v-model="readiness"><option value="unsure">尚不确定，先看饮食建议</option><option value="comfortable">可轻松步行，近期无不适且无已知运动限制</option><option value="limited">有运动不适、伤病或医生限制</option></select></label>
        <label class="advice-check"><input v-model="specialCare" type="checkbox">有肾病、孕期或特殊饮食／运动医嘱，需要专业人员制定方案</label>
      </fieldset>
      <div v-if="context.service.configured" class="advice-model"><label class="advice-check"><input v-model="useModel" type="checkbox" :disabled="busy">让小康进一步筛选建议</label><p class="muted">勾选后，将已选报告的已入档指标、上述活动情况及已授权当前服务的健康记忆发送至 {{ context.service.model }}（{{ context.service.memory_destination }}）。</p></div>
      <button class="primary wide" :disabled="busy || !canWrite || !reportIds.length || reportIds.length > 3" @click="generate">{{ busy ? '正在处理…' : '生成饮食与运动建议' }}</button>
      <p v-if="!canWrite" class="muted">生成并保存建议需要这位成员的维护权限。</p>
    </template>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="notice" class="message success" role="status">{{ notice }}</p>
    <section v-if="advice" class="advice-results">
      <h3>{{ advice.state === 'confirmed' ? '已确认的生活安排' : '建议草稿' }}</h3><p class="muted">{{ advice.mode === 'model' ? advice.model + ' 筛选 · ' : '本地档案整理 · ' }}根据已确认指标和生活建议资料生成</p>
      <p v-for="warning in advice.warnings" :key="warning" class="advice-warning">{{ warning }}</p>
      <p v-if="changedInputs" class="error">选取的资料或活动情况已改变，请重新生成建议。</p>
      <article v-for="action in advice.actions" :key="action.id" class="advice-action">
        <label class="advice-check"><input v-model="selectedActions" :value="action.id" type="checkbox" :disabled="busy || advice.state === 'confirmed'"><b>{{ action.title }}</b></label>
        <p><strong>{{ action.kind === '运动' ? '活动时留意' : '尽量减少' }}</strong>{{ action.reduce }}</p>
        <p><strong>{{ action.kind === '运动' ? '从这里开始' : '可以这样替换' }}</strong>{{ action.alternative }}</p><p class="muted">{{ action.note }}</p>
        <small>{{ action.basis }}</small><a v-for="id in action.evidence_ids" :key="id" :href="`/api/v1/members/${memberId}/reports/${advice.evidence.find(row => row.id === id)?.report_id}/file`" target="_blank" rel="noopener">{{ sourceText(id) }} ↗</a>
        <a :href="action.reference" target="_blank" rel="noopener">查看生活建议依据 ↗</a>
      </article>
      <template v-if="advice.state !== 'confirmed'">
        <label>七天计划开始日期<input v-model="start" type="date" :min="context?.today" required :disabled="busy"></label>
        <label class="advice-check"><input v-model="checked" type="checkbox" :disabled="busy">已核对自身过敏、用药及医生限制，确认所选目标适合当前情况</label>
        <button class="primary wide" :disabled="busy || !canWrite || !canSupervise || !checked || !selectedActions.length || !!changedInputs" @click="confirm">确认并加入七天计划</button>
      </template>
      <p v-else class="muted">已加入 {{ advice.plan_ids.length }} 项计划，可在下方记录实际完成情况。</p>
    </section>
  </section>
</template>

<style scoped>
.lifestyle-advice { padding:22px; margin-bottom:22px; }
header { display:flex; align-items:flex-start; gap:12px; margin-bottom:20px; }
header svg { flex-shrink:0; color:#205ce8; }
fieldset { min-width:0; border:1px solid #e3e1f1; border-radius:13px; padding:15px; margin:15px 0; display:grid; gap:14px; }
legend { font-size:13px; padding:0 5px; font-weight:600; }
.advice-report,.advice-check { display:flex; flex-direction:row; align-items:flex-start; gap:10px; line-height:1.7; }
.advice-report span { min-width:0; overflow-wrap:anywhere; }
.advice-report svg { flex-shrink:0; margin-top:3px; }
.advice-report input,.advice-check input { flex-shrink:0; width:17px; height:17px; margin-top:3px; }
.advice-report small,.advice-memories small { display:block; margin-top:5px; }
.advice-memories { margin:18px 0; font-size:13px; }
.advice-memories summary { cursor:pointer; }
.advice-memories p { background:#f6f5fc; padding:12px; border-radius:8px; margin-top:12px; overflow-wrap:anywhere; }
.advice-model { margin:18px 0; }
.advice-model p { overflow-wrap:anywhere; margin-top:10px; }
.advice-results { border-top:1px solid #e3e1f1; padding-top:20px; margin-top:22px; }
.advice-warning { background:#fff6e9; color:#76522d; padding:12px; border-radius:10px; font-size:12px; }
.advice-action { border:1px solid #e3e1f1; border-radius:14px; padding:16px; margin:15px 0; }
.advice-action p { margin:10px 0; font-size:13px; }
.advice-action strong { display:block; font-weight:500; color:#7b7893; font-size:12px; }
.advice-action a { display:block; font-size:11px; line-height:1.8; margin-top:8px; overflow-wrap:anywhere; }
.advice-results > label { margin:16px 0; }
.error,.success { margin-top:15px; }
</style>
