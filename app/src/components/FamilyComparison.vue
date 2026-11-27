<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { Network, Check, ChevronRight, ShieldCheck, FileText, RefreshCw, ExternalLink, Users } from 'lucide-vue-next'
import MemberAvatar from './MemberAvatar.vue'
type Member = { id: number; name: string; relation: string; scopes: string[] }
type Assessment = { lab_high: boolean; risk_high: boolean; cutpoint: number | null; lab_label: string; risk_label: string }
type Record = { id: number; code: string; value: number; unit: string; measured_at: string; condition: string; ref_low: number | null; ref_high: number | null; valid: boolean; source_kind: string; report_name: string | null; source_url: string | null; assessment: Assessment | null }
type ComparedMember = { id: number; name: string; relation: string; status: string; note: string; record: Record | null; options: Record[] }
type Relationship = { first_member_id: number; second_member_id: number; kind: string; revision: number; can_edit: boolean; confirmed_at: string | null }
type Signal = { member_ids: number[]; names: string; relationship: string; family_signal: boolean; status: string; title: string; text: string; basis?: string; next_step?: string; unit_note: string }
type Comparison = { members: ComparedMember[]; relationships: Relationship[]; signals: Signal[]; relationship_options: { [key: string]: string }; references: { title: string; url: string }[]; note: string }
const props = defineProps<{ members: Member[]; memberId: number; request: (path: string, options?: RequestInit) => Promise<any> }>()
const emit = defineEmits<{ records: [memberId: number, code: string] }>()
const available = ref<Member[]>(props.members.filter(member => member.scopes.includes('read')))
const selected = ref<number[]>(available.value.some(member => member.id === props.memberId) ? [props.memberId] : [])
const choices = ref<{ [key: number]: number }>({})
const result = ref<Comparison | null>(null)
const relationDrafts = ref<{ [key: string]: string }>({})
const relationChecked = ref<{ [key: string]: boolean }>({})
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const relationsElement = ref<HTMLElement>()
const canCompare = computed(() => selected.value.length >= 2 && selected.value.length <= 6 && !loading.value && !saving.value)
let version = 0
let alive = true
let poll: ReturnType<typeof setInterval> | undefined
function pairKey(row: Relationship) { return `${row.first_member_id}-${row.second_member_id}` }
function nameOf(id: number) { return result.value?.members.find(member => member.id === id)?.name || available.value.find(member => member.id === id)?.name || '成员' }
function toggle(id: number) {
  if (loading.value || saving.value) return
  if (selected.value.includes(id)) selected.value = selected.value.filter(value => value !== id)
  else if (selected.value.length < 6) selected.value = [...selected.value, id]
  else return
  ++version
  result.value = null
  choices.value = {}
  error.value = ''
}
async function refreshAccess() {
  try {
    const members: Member[] = await props.request('/members')
    if (!alive) return
    available.value = members.filter(member => member.scopes.includes('read'))
    const allowed = new Set(available.value.map(member => member.id))
    if (selected.value.some(id => !allowed.has(id))) {
      ++version
      result.value = null
      selected.value = selected.value.filter(id => allowed.has(id))
      choices.value = {}
      error.value = '成员访问权限已变化，已收起对照内容，请重新选择。'
    }
  } catch { /* Compare requests independently check every selected member's permission. */ }
}
async function compare() {
  if (selected.value.length < 2 || selected.value.length > 6) return
  const current = ++version
  loading.value = true
  error.value = ''
  try {
    const data: Comparison = await props.request('/family/lpa/compare', { method: 'POST', body: JSON.stringify({ member_ids: selected.value, record_choices: choices.value }) })
    if (version !== current || !alive) return
    result.value = data
    relationDrafts.value = Object.fromEntries(data.relationships.map(row => [pairKey(row), row.kind]))
    relationChecked.value = {}
  } catch (e) {
    if (version === current && alive) {
      result.value = null
      error.value = (e as Error).message
      await refreshAccess()
    }
  } finally { if (alive) loading.value = false }
}
async function chooseRecord(memberId: number, event: Event) {
  const value = (event.target as HTMLSelectElement).value
  if (value) choices.value[memberId] = Number(value)
  else delete choices.value[memberId]
  await compare()
}
async function saveRelationship(row: Relationship) {
  const key = pairKey(row)
  if (!relationChecked.value[key] || saving.value || loading.value) return
  saving.value = true
  error.value = ''
  try {
    await props.request(`/family/relationships/${row.first_member_id}/${row.second_member_id}`, { method: 'PUT', body: JSON.stringify({ kind: relationDrafts.value[key], revision: row.revision, confirmed: true }) })
    await compare()
  } catch (e) { error.value = (e as Error).message }
  finally { saving.value = false }
}
function range(record: Record) {
  if (record.ref_low !== null && record.ref_high !== null) return `${record.ref_low}–${record.ref_high} ${record.unit}`
  if (record.ref_high !== null) return `≤ ${record.ref_high} ${record.unit}`
  if (record.ref_low !== null) return `≥ ${record.ref_low} ${record.unit}`
  return '报告未注明'
}
onMounted(() => { refreshAccess(); poll = setInterval(refreshAccess, 15000); window.addEventListener('focus', refreshAccess) })
onUnmounted(() => { alive = false; ++version; clearInterval(poll); window.removeEventListener('focus', refreshAccess) })
</script>

<template>
  <section class="family-comparison">
    <header class="family-intro"><span><Network :size="27" /></span><div><h1>家庭 Lp(a) 对照</h1><p>从已确认记录中查找家族共同升高线索</p></div></header>
    <section class="family-card family-selection"><h2>选择需要对照的家人</h2><p>选择 2–6 位已获资料查看授权的成员。</p><div class="family-member-options"><button v-for="member in available" :key="member.id" :aria-pressed="selected.includes(member.id)" :aria-label="'对照选择' + member.name" :class="{ selected: selected.includes(member.id) }" :disabled="loading || saving || (!selected.includes(member.id) && selected.length >= 6)" @click="toggle(member.id)"><MemberAvatar :member-id="member.id" :relation="member.relation" /><span>{{ member.name }}<small>{{ member.relation }}</small></span><Check v-if="selected.includes(member.id)" :size="18" /></button></div><p v-if="available.length < 2" class="family-empty">目前可查看资料的成员不足两位，可先在“我的家人”建立档案或取得资料查看授权。</p><button class="primary wide" :disabled="!canCompare" @click="compare"><RefreshCw :size="16" />{{ loading ? '正在读取记录…' : result ? '更新对照' : '查看对照' }}</button></section>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div class="family-privacy"><ShieldCheck :size="17" /><span>只读取所选成员的已确认 Lp(a) 记录，本页在本地生成提示。</span></div>
    <template v-if="result">
      <section class="family-records"><h2 class="family-section-title">用于对照的检测记录</h2><article v-for="member in result.members" :key="member.id" class="family-card family-member-record"><header><MemberAvatar :member-id="member.id" :relation="member.relation" /><div><h3>{{ member.name }}</h3><small>{{ member.relation }}</small></div><span class="family-status">{{ member.status === 'ready' ? '已确认记录' : member.status === 'missing' ? '待补充' : '待核对' }}</span></header><template v-if="member.record"><p class="family-value">{{ member.record.value }} <span>{{ member.record.unit }}</span></p><dl><dt>检测日期</dt><dd>{{ member.record.measured_at.replace('T', ' ') }}</dd><dt>报告参考范围</dt><dd>{{ range(member.record) }}</dd><dt>测量条件</dt><dd>{{ member.record.condition }}</dd><dt>记录来源</dt><dd>{{ member.record.source_kind }} · #{{ member.record.id }}</dd></dl><div class="family-flags"><p :class="{ flagged: member.record.assessment?.lab_high }">{{ member.record.assessment?.lab_label }}</p><p :class="{ flagged: member.record.assessment?.risk_high }">{{ member.record.assessment?.risk_label }}<small v-if="member.record.assessment?.cutpoint !== null">成人切点 ≥ {{ member.record.assessment?.cutpoint }} {{ member.record.unit }}</small></p></div><a v-if="member.record.source_url" class="family-source" :href="member.record.source_url" target="_blank" rel="noopener"><FileText :size="16" />查看原报告<ExternalLink :size="13" /></a><button v-else class="family-source" @click="emit('records', member.id, member.record!.code)"><FileText :size="16" />查看手工记录<ChevronRight :size="15" /></button></template><p class="family-record-note">{{ member.note }}</p><label v-if="member.options.some(option => option.valid)" class="family-record-picker">使用的检测记录<select :value="choices[member.id] || ''" :aria-label="member.name + '用于对照的记录'" :disabled="loading || saving" @change="chooseRecord(member.id, $event)"><option value="">自动选择最近记录</option><option v-for="option in member.options.filter(option => option.valid)" :key="option.id" :value="option.id">{{ option.measured_at.replace('T', ' ') }} · {{ option.value }} {{ option.unit }} · #{{ option.id }}</option></select></label><button v-if="member.status !== 'ready'" class="secondary wide" @click="emit('records', member.id, '')">去确认或补充记录<ChevronRight :size="16" /></button></article></section>
      <section ref="relationsElement" class="family-relations"><h2 class="family-section-title">核实血缘关系</h2><p class="family-explanation">家庭成员的称呼不会自动作为血缘证据。关系保存后，可在后续对照中复用。</p><article v-for="row in result.relationships" :key="pairKey(row)" class="family-card family-relation-card"><h3><Users :size="17" />{{ nameOf(row.first_member_id) }}与{{ nameOf(row.second_member_id) }}</h3><label>已核实的关系<select v-model="relationDrafts[pairKey(row)]" :aria-label="nameOf(row.first_member_id) + '与' + nameOf(row.second_member_id) + '的血缘关系'" :disabled="!row.can_edit || saving || loading" @change="relationChecked[pairKey(row)] = false"><option v-for="(label, kind) in result.relationship_options" :key="kind" :value="kind">{{ label }}</option></select></label><template v-if="row.can_edit"><label class="family-relation-check"><input v-model="relationChecked[pairKey(row)]" type="checkbox" :disabled="saving || loading"><span>我已核实以上血缘关系</span></label><button class="secondary wide" :disabled="saving || loading || !relationChecked[pairKey(row)] || relationDrafts[pairKey(row)] === row.kind" @click="saveRelationship(row)">{{ saving ? '保存中…' : '保存关系并更新提示' }}</button></template><p v-else class="family-explanation">修改关系需要同时拥有两位成员的管理权限。</p></article></section>
      <section class="family-signals"><h2 class="family-section-title">对照提示</h2><article v-for="signal in result.signals" :key="signal.member_ids.join('-')" class="family-signal" :class="{ elevated: signal.family_signal }"><span class="family-signal-pair">{{ signal.names }} · {{ signal.relationship }}</span><h3>{{ signal.title }}</h3><p>{{ signal.text }}</p><button v-if="signal.status === 'relationship_required'" class="text-link family-relation-jump" @click="relationsElement?.scrollIntoView({ behavior: 'smooth', block: 'start' })">核实血缘关系<ChevronRight :size="15" /></button><p v-if="signal.basis">{{ signal.basis }}</p><p v-if="signal.unit_note" class="family-unit-note">{{ signal.unit_note }}</p><p v-if="signal.next_step" class="family-next-step">{{ signal.next_step }}</p></article></section>
      <details class="family-guidance"><summary>提示依据与适用范围</summary><p>成人 Lp(a) 风险提示切点为 50 mg/dL 或 125 nmol/L；mg/L 按质量单位对应为 500 mg/L。这里分别按原单位评估，不在 mg/dL 与 nmol/L 之间作固定比例换算。</p><p>超出医院参考范围与达到指南切点分别呈现。未成年人或年龄未知的检测记录不套用本页成人切点。提示仅反映所列检测记录，不能确定遗传来源或确诊疾病。</p><a v-for="reference in result.references" :key="reference.url" :href="reference.url" target="_blank" rel="noopener">{{ reference.title }}<ExternalLink :size="13" /></a></details>
    </template>
  </section>
</template>
