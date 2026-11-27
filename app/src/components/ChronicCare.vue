<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { CalendarCheck, Plus, Pencil, Activity, Check, X } from 'lucide-vue-next'
import { clinicalDay } from '../health-overview'

type Goal = { id: number; code: string; name: string; unit: string; low: number | null; high: number | null; condition: string; source: string; goal_date: string; state: string; revision: number; comparison: string; latest: { id: number; value: number; measured_at: string } | null }
type Followup = { id: number; title: string; due_date: string; note: string; state: string; revision: number; urgency: string; days_until: number; completed_at: string | null }
const props = withDefaults(defineProps<{ memberId: number; canRead: boolean; canWrite: boolean; compact?: boolean; followupsOnly?: boolean; request: (path: string, options?: RequestInit) => Promise<any> }>(), { compact: false })
const emit = defineEmits<{ changed: []; trend: [code: string, condition: string]; manage: [] }>()
const goals = ref<Goal[]>([])
const followups = ref<Followup[]>([])
const catalog = ref<Record<string, { name: string; unit: string }>>({})
const today = ref(new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Shanghai' }))
const serverWrite = ref(false)
const writable = computed(() => props.canWrite && serverWrite.value)
const loading = ref(true)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const editor = ref<'goal' | 'followup' | ''>('')
const editId = ref<number | null>(null)
const revision = ref(0)
const showHistory = ref(false)
const goalForm = ref({ code: 'ldl', low: '' as string | number, high: '' as string | number, condition: '', source: '', goal_date: today.value, state: 'active' })
const followupForm = ref({ title: '', due_date: today.value, note: '', state: 'pending' })
const visibleGoals = computed(() => goals.value.filter(row => showHistory.value || row.state === 'active'))
const visibleFollowups = computed(() => followups.value.filter(row => showHistory.value || row.state === 'pending'))
const reminders = computed(() => followups.value.filter(row => row.state === 'pending' && row.days_until <= 7))
let alive = true
let version = 0
let poll: ReturnType<typeof setInterval> | undefined

async function load() {
  const current = ++version
  if (!props.canRead) { goals.value = []; followups.value = []; serverWrite.value = false; loading.value = false; return }
  try {
    const data = await props.request(`/members/${props.memberId}/care`)
    if (!alive || current !== version) return
    goals.value = data.goals; followups.value = data.followups; today.value = data.today; serverWrite.value = data.can_write
    if (!writable.value) editor.value = ''
  } catch (e) {
    if (!alive || current !== version) return
    goals.value = []; followups.value = []; serverWrite.value = false; editor.value = ''; error.value = (e as Error).message
  } finally { if (alive && current === version) loading.value = false }
}
function editGoal(row?: Goal) {
  editId.value = row?.id ?? null; revision.value = row?.revision ?? 0
  goalForm.value = { code: row?.code || 'ldl', low: row?.low ?? '', high: row?.high ?? '', condition: row?.condition || '', source: row?.source || '', goal_date: row?.goal_date || today.value, state: row?.state || 'active' }
  editor.value = 'goal'; error.value = ''; notice.value = ''
}
function editFollowup(row?: Followup) {
  editId.value = row?.id ?? null; revision.value = row?.revision ?? 0
  followupForm.value = { title: row?.title || '', due_date: row?.due_date || today.value, note: row?.note || '', state: row?.state || 'pending' }
  editor.value = 'followup'; error.value = ''; notice.value = ''
}
async function save(kind: 'goals' | 'followups', body: Record<string, unknown>, identifier = editId.value, rev = revision.value) {
  if (busy.value || !writable.value) return
  busy.value = true; error.value = ''; notice.value = ''
  const memberId = props.memberId
  try {
    await props.request(`/members/${memberId}/care/${kind}${identifier ? '/' + identifier : ''}`, { method: identifier ? 'PUT' : 'POST', body: JSON.stringify({ ...body, ...(identifier ? { revision: rev } : {}) }) })
    if (!alive || memberId !== props.memberId) return
    editor.value = ''; notice.value = '已保存'; emit('changed'); await load()
  } catch (e) {
    if (!alive || memberId !== props.memberId) return
    error.value = (e as Error).message; await load()
  } finally { if (alive) busy.value = false }
}
function saveGoal() {
  if (goalForm.value.low === '' && goalForm.value.high === '') { error.value = '至少填写一个目标界限'; return }
  return save('goals', { ...goalForm.value, low: goalForm.value.low === '' ? null : Number(goalForm.value.low), high: goalForm.value.high === '' ? null : Number(goalForm.value.high) })
}
function changeFollowup(row: Followup, state: string) {
  return save('followups', { title: row.title, due_date: row.due_date, note: row.note, state }, row.id, row.revision)
}
function followupStatus(row: Followup) {
  if (row.state === 'done') return '已完成'
  if (row.state === 'cancelled') return '已取消'
  if (row.days_until < 0) return `已逾期 ${Math.abs(row.days_until)} 天`
  return row.days_until === 0 ? '今天复查' : `${row.days_until} 天后`
}
function target(row: Goal) {
  if (row.low === null) return `≤ ${row.high} ${row.unit}`
  if (row.high === null) return `≥ ${row.low} ${row.unit}`
  return `${row.low} - ${row.high} ${row.unit}`
}
function refresh() { if (!busy.value) void load() }
watch(() => [props.memberId, props.canRead], () => { editor.value = ''; error.value = ''; notice.value = ''; goals.value = []; followups.value = []; loading.value = true; void load() })
onMounted(async () => {
  void load()
  if (!props.compact && !props.followupsOnly) {
    try { catalog.value = await props.request('/catalog') } catch { /* The care request reports access or connection failures. */ }
  }
  window.addEventListener('focus', refresh)
  poll = setInterval(refresh, 30000)
})
onUnmounted(() => { alive = false; version++; clearInterval(poll); window.removeEventListener('focus', refresh) })
</script>

<template>
  <section v-if="canRead" class="care-section" :class="{ 'care-compact': compact }">
    <p v-if="loading" class="empty">正在读取目标与复查安排…</p>
    <p v-if="error" class="message error" role="alert">{{ error }}</p>
    <p v-if="notice && !compact" class="message success" role="status">{{ notice }}</p>
    <template v-if="!loading">
      <section v-if="compact" class="card care-reminders">
        <div class="section-heading"><h2><CalendarCheck :size="20" />复查提醒</h2><small>{{ reminders.length }} 项待办</small></div>
        <div v-for="row in reminders.slice(0, 4)" :key="row.id" class="care-reminder"><div><b>{{ row.title }}</b><p>{{ row.due_date }}</p></div><span :class="{ 'care-overdue': row.days_until < 0 }">{{ followupStatus(row) }}</span></div>
        <p v-if="!reminders.length" class="muted">近期暂无待办复查，可在慢病跟踪中安排。</p>
        <p v-else-if="reminders.length > 4" class="muted">其余 {{ reminders.length - 4 }} 项可在慢病跟踪中查看。</p>
        <button class="text-link" @click="emit('manage')">查看目标与复查安排</button>
      </section>
      <template v-else>
        <div class="section-heading"><div><h2>{{ followupsOnly ? '近期安排' : '目标与复查' }}</h2><p class="muted">{{ followupsOnly ? '查看待办与已完成记录' : '保存就诊时的目标和后续安排' }}</p></div><label class="care-history"><input v-model="showHistory" type="checkbox">显示历史</label></div>
        <form v-if="editor === 'goal' && writable" class="card care-form" @submit.prevent="saveGoal">
          <div class="section-heading"><h3>{{ editId ? '编辑目标' : '记录医生目标' }}</h3><button type="button" class="icon-btn" :disabled="busy" aria-label="关闭目标表单" @click="editor = ''"><X :size="20" /></button></div>
          <label>指标<select v-model="goalForm.code" required><option v-for="(item, code) in catalog" :key="code" :value="code">{{ item.name }} {{ item.unit }}</option></select></label>
          <div class="care-form-pair"><label>目标下限<input v-model="goalForm.low" type="number" min="0" step="any" placeholder="可留空"></label><label>目标上限<input v-model="goalForm.high" type="number" min="0" step="any" placeholder="可留空"></label></div>
          <p class="muted">单位 {{ catalog[goalForm.code]?.unit || '无量纲' }}，上下限按医生建议填写。</p>
          <label>测量条件<input v-model="goalForm.condition" required maxlength="64" placeholder="如空腹、静息"></label>
          <label>目标记录日期<input v-model="goalForm.goal_date" required type="date" :max="today"></label>
          <label>目标来源<textarea v-model="goalForm.source" required maxlength="300" rows="2" placeholder="如某医院某科门诊，医生建议"></textarea></label>
          <label v-if="editId">状态<select v-model="goalForm.state"><option value="active">使用中</option><option value="archived">已停用</option></select></label>
          <button class="primary" :disabled="busy">{{ busy ? '正在保存…' : '保存目标' }}</button>
        </form>
        <form v-if="editor === 'followup' && writable" class="card care-form" @submit.prevent="save('followups', followupForm)">
          <div class="section-heading"><h3>{{ editId ? '编辑复查' : '安排复查' }}</h3><button type="button" class="icon-btn" :disabled="busy" aria-label="关闭复查表单" @click="editor = ''"><X :size="20" /></button></div>
          <label>复查事项<input v-model="followupForm.title" required maxlength="100" placeholder="如复查血脂，携带近期记录"></label>
          <label>计划日期<input v-model="followupForm.due_date" required type="date"></label>
          <label>备注<textarea v-model="followupForm.note" maxlength="500" rows="2" placeholder="医院、科室及准备事项"></textarea></label>
          <label>状态<select v-model="followupForm.state"><option value="pending">待办</option><option value="done">已完成</option><option value="cancelled">已取消</option></select></label>
          <button class="primary" :disabled="busy">{{ busy ? '正在保存…' : '保存复查' }}</button>
        </form>
        <section v-if="!followupsOnly" class="card care-goals">
          <div class="section-heading"><h3><Activity :size="19" />医生目标</h3><button v-if="writable" class="secondary" :disabled="busy" @click="editGoal()"><Plus :size="16" />记录目标</button></div>
          <article v-for="row in visibleGoals" :key="row.id" class="care-item">
            <div class="section-heading"><b>{{ row.name }}</b><button v-if="writable" class="icon-btn" :disabled="busy" :aria-label="'编辑' + row.name + '目标'" @click="editGoal(row)"><Pencil :size="17" /></button></div>
            <p class="care-target">{{ target(row) }}<small v-if="row.state === 'archived'">已停用</small></p>
            <p>{{ row.condition }} · {{ row.goal_date }}</p><p class="muted">来源 {{ row.source }}</p>
            <button v-if="row.latest" class="text-link" @click="emit('trend', row.code, row.condition)">最近 {{ row.latest.measured_at.slice(0, 10) }} · {{ row.latest.value }} {{ row.unit }} · {{ { within: '目标范围内', below: '低于目标下限', above: '高于目标上限' }[row.comparison as 'within' | 'below' | 'above'] }}<Activity :size="15" /></button>
            <p v-else-if="row.state === 'active'" class="muted">{{ ['未注明', '未知'].includes(row.condition) ? '测量条件尚未明确，补充条件后可比较目标。' : '目标记录日期后暂无相同条件的测量可供比较。' }}</p>
          </article>
          <p v-if="!visibleGoals.length" class="empty">暂无{{ showHistory ? '' : '使用中' }}目标</p>
        </section>
        <section id="health-followups" class="card care-followups">
          <div class="section-heading"><h3><CalendarCheck :size="19" />复查安排</h3><button v-if="writable" class="secondary" :disabled="busy" @click="editFollowup()"><Plus :size="16" />安排复查</button></div>
          <article v-for="row in visibleFollowups" :key="row.id" class="care-item">
            <div class="section-heading"><b>{{ row.title }}</b><button v-if="writable" class="icon-btn" :disabled="busy" :aria-label="'编辑复查' + row.title" @click="editFollowup(row)"><Pencil :size="17" /></button></div>
            <p :class="{ 'care-overdue': row.state === 'pending' && row.days_until < 0 }">{{ row.due_date }} · {{ followupStatus(row) }}</p>
            <p v-if="row.state === 'done' && row.completed_at" class="muted">完成日期 {{ clinicalDay(new Date(row.completed_at)) }}</p><p v-if="row.note" class="muted">{{ row.note }}</p>
            <button v-if="writable && row.state === 'pending'" class="secondary" :disabled="busy" @click="changeFollowup(row, 'done')"><Check :size="16" />标记完成</button>
            <button v-if="writable && row.state !== 'pending'" class="text-link" :disabled="busy" @click="changeFollowup(row, 'pending')">恢复待办</button>
          </article>
          <p v-if="!visibleFollowups.length" class="empty">暂无{{ showHistory ? '' : '待办' }}复查安排</p>
        </section>
      </template>
    </template>
  </section>
</template>

<style scoped>
.care-section { display: grid; gap: 18px; margin: 20px 0; }
.care-section h2, .care-section h3 { display: flex; align-items: center; gap: 8px; margin: 0; }
.care-section .section-heading { gap: 12px; }
.care-history { display: flex; align-items: center; gap: 6px; white-space: nowrap; font-size: 13px; }
.care-history input { width: auto; }
.care-form { display: grid; gap: 14px; }
.care-form label { display: grid; gap: 7px; font-size: 14px; }
.care-form-pair { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.care-form input, .care-form select, .care-form textarea { width: 100%; min-width: 0; }
.care-item { padding: 16px 0; border-top: 1px solid #e8e6f0; }
.care-item:first-of-type { margin-top: 14px; }
.care-item p { margin: 6px 0 10px; line-height: 1.6; overflow-wrap: anywhere; }
.care-item .text-link { white-space: normal; text-align: left; line-height: 1.6; }
.care-item .care-target { font-size: 20px; font-weight: 600; color: #52459b; }
.care-target small { font-size: 12px; font-weight: 400; margin-left: 10px; }
.care-reminder { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 12px 0; border-top: 1px solid #e8e6f0; }
.care-reminder p { margin: 5px 0 0; color: #767389; font-size: 13px; }
.care-reminder span { font-size: 13px; flex-shrink: 0; }
.care-overdue { color: #a84839; }
.care-compact { margin-top: 0; }
@media (max-width: 420px) { .care-section > .section-heading { align-items: flex-start; flex-wrap: wrap; } }
</style>
