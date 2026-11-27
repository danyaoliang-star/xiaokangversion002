<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { isAndroidHost } from '../apple-health'
const androidHost = isAndroidHost()
import { X, FileCheck2, Plus, Check, ExternalLink, Activity, RotateCw } from 'lucide-vue-next'
type Catalog = Record<string, { name: string; unit: string; group: string }>
type Candidate = { name: string; value: string; unit: string; reference: string; source: string; source_index: number; code: string; ref_low: number | null; ref_high: number | null; condition: string; suggested: boolean }
type Row = { key: number; selected: boolean; code: string; value: string; unit: string; condition: string; ref_low: string; ref_high: string; source_index: number | null; source: string; original: string; existing: boolean; record_id?: number }
type SavedRecord = { id: number; code: string; value: number; measured_at: string; condition: string; ref_low: number | null; ref_high: number | null }
type Measurement = { value: number; unit: string; ref_low: number | null; ref_high: number | null }
type Confirmation = { report_date: string; confirmed_at: string; records: SavedRecord[]; snapshot?: { items: { observation_id: number; source_index: number | null; original_measurement?: Measurement }[] } }
type ReviewData = { revision: number; report_date: string | null; ocr_status: string; catalog: Catalog; unit_factors?: Record<string, Record<string, number>>; candidates: Candidate[]; existing_records: SavedRecord[]; confirmation: Confirmation | null; data_states?: { source_index: number; state: string; issues: string[] }[]; duplicate: { id: number; name: string; confirmed: boolean } | null }
const props = defineProps<{ memberId: number; memberName: string; reportId: number; reportName: string; mime: string; canWrite: boolean; request: (path: string, options?: RequestInit) => Promise<any> }>()
const emit = defineEmits<{ close: []; saved: []; trend: [code: string, condition: string]; duplicate: [id: number]; analyze: [] }>()
const data = ref<ReviewData | null>(null)
const rows = ref<Row[]>([])
const reportDate = ref('')
const acknowledged = ref(false)
const loading = ref(true)
const saving = ref(false)
const editing = ref(false)
const error = ref('')
const mobileTab = ref('校对')
const fieldsElement = ref<HTMLElement>()
const today = new Date().toLocaleDateString('sv-SE')
let key = 0
const base = `/members/${props.memberId}/reports/${props.reportId}`
const originalUrl = `/api/v1${base}/file`
const selected = computed(() => rows.value.filter(row => row.selected && !row.existing))
const catalog = computed(() => data.value?.catalog || {})
const completed = computed(() => editing.value ? null : data.value?.confirmation)
const originalMeasurements = computed(() => new Map(completed.value?.snapshot?.items.map(item => [item.observation_id, item.original_measurement])))
const ready = computed(() => data.value?.ocr_status === 'done')
const reviewState = computed(() => JSON.stringify([reportDate.value, editing.value, rows.value]))
const savedState = ref('')
const discardDialog = ref<HTMLDialogElement>()
let leaveReview: (() => void) | undefined
function confirmLeaving(next: () => void) {
  if (saving.value) return true
  if (!savedState.value || savedState.value === reviewState.value) return false
  if (!discardDialog.value?.open) {
    leaveReview = next
    discardDialog.value?.showModal()
  }
  return true
}
function finishDiscard(discard: boolean) {
  const next = leaveReview
  leaveReview = undefined
  discardDialog.value?.close()
  if (discard) {
    savedState.value = reviewState.value
    next?.()
  }
}
function closeReview() {
  if (!confirmLeaving(() => emit('close'))) emit('close')
}
function runAfterReview(next: () => void) {
  if (!confirmLeaving(next)) next()
}
defineExpose({ closeReview, confirmLeaving })

function unitFactor(row: Row) {
  const unit = row.unit.replace(/\s+/g, '').replace(/µ/g, 'μ').replace(/mo1/gi, 'mol').toLowerCase()
  if (unit === catalog.value[row.code]?.unit.toLowerCase()) return 1
  return Object.entries(data.value?.unit_factors?.[row.code] || {}).find(([source]) => source.toLowerCase() === unit)?.[1]
}
function conversion(row: Row) {
  const factor = unitFactor(row)
  if (factor === undefined || factor === 1 || problem(row)) return ''
  const format = (value: string) => Number((Number(value) * factor).toPrecision(7))
  const low = row.ref_low === '' ? '' : `下限 ${format(row.ref_low)}`
  const high = row.ref_high === '' ? '' : `上限 ${format(row.ref_high)}`
  const range = [low, high].filter(Boolean).join('，')
  return `${format(row.value)} ${catalog.value[row.code].unit}${range ? '（参考' + range + '）' : ''}`
}
function problem(row: Row) {
  if (!catalog.value[row.code]) return '请选择指标项目'
  if (!row.value.trim() || !/^\d+(\.\d+)?$/.test(row.value) || !Number.isFinite(Number(row.value))) return '请输入原件上的明确数值；带 < 或 > 的结果暂不直接入档'
  if (['sbp', 'dbp'].includes(row.code) && Number(row.value) <= 0) return '血压结果须大于零'
  if (unitFactor(row) === undefined) return '这个单位无法可靠换算，请核对原件'
  if (!row.condition.trim()) return '请填写测量条件，不明确时填写“未注明”'
  if (row.code === 'fbg' && row.condition.trim() !== '空腹') return '请核实空腹条件，不明确时选择“葡萄糖”'
  for (const value of [row.ref_low, row.ref_high]) if (value !== '' && (!Number.isFinite(Number(value)) || Number(value) < 0)) return '参考范围须为零或正数'
  if (row.ref_low !== '' && row.ref_high !== '' && Number(row.ref_low) > Number(row.ref_high)) return '参考范围下限不能大于上限'
  if (selected.value.filter(item => item.code === row.code).length > 1) return '项目重复，请只保留一项'
  return ''
}
const invalid = computed(() => selected.value.some(row => !!problem(row)))
const canSave = computed(() => !loading.value && !saving.value && props.canWrite && !completed.value && ready.value && selected.value.length > 0 && !invalid.value && acknowledged.value && !!reportDate.value && reportDate.value <= today)
function rangeFlag(record: SavedRecord) {
  if ((record.ref_low !== null && record.value < record.ref_low) || (record.ref_high !== null && record.value > record.ref_high)) return '超出报告参考范围'
  return record.ref_low === null && record.ref_high === null ? '未填写参考范围' : '报告参考范围内'
}
async function load() {
  loading.value = true; error.value = ''
  try {
    data.value = await props.request(base + '/review')
    reportDate.value = data.value!.report_date || ''
    acknowledged.value = false
    const existingCodes = new Set(data.value!.existing_records.map(record => record.code))
    const selectedCodes = new Set<string>()
    rows.value = data.value!.candidates.map(item => {
      const existing = existingCodes.has(item.code)
      const selected = item.suggested && !existing && !selectedCodes.has(item.code)
      if (selected) selectedCodes.add(item.code)
      return { key: ++key, selected, code: item.code, value: item.value, unit: item.unit, condition: item.code === 'fbg' ? '空腹' : item.condition,
        ref_low: item.ref_low === null ? '' : String(item.ref_low), ref_high: item.ref_high === null ? '' : String(item.ref_high),
        source_index: item.source_index, source: item.source, original: `${item.name} ${item.value} ${item.unit}（参考 ${item.reference || '未注明'}）`, existing }
    })
    savedState.value = reviewState.value
  } catch (e) { error.value = (e as Error).message }
  finally { loading.value = false }
}
function startCorrection() {
  if (!data.value || !props.canWrite) return
  editing.value = true
  acknowledged.value = false
  rows.value = data.value.existing_records.map(record => {
    const snapshot = data.value!.confirmation?.snapshot?.items.find(item => item.observation_id === record.id)
    const savedSource = snapshot?.source_index
    const item = savedSource != null ? data.value!.candidates[savedSource] : data.value!.candidates.find(item => item.code === record.code)
    const original = snapshot?.original_measurement || { ...record, unit: catalog.value[record.code]?.unit || '' }
    return { key: ++key, selected: true, existing: false, code: record.code, value: String(original.value),
      unit: original.unit, condition: record.condition,
      ref_low: original.ref_low === null ? '' : String(original.ref_low), ref_high: original.ref_high === null ? '' : String(original.ref_high),
      source_index: item?.source_index ?? null, source: item?.source || '', original: '已保存记录（修改前内容会保留在审计历史中）', record_id: record.id }
  })
  savedState.value = reviewState.value
}
function selectCode(row: Row) {
  // Changing a project never silently rewrites the measured value or original unit.
  row.existing = !editing.value && !!data.value?.existing_records.some(record => record.code === row.code)
  if (row.existing) row.selected = false
  if (row.code === 'fbg') row.condition = '空腹'
}
function addRow() {
  rows.value.push({ key: ++key, selected: true, code: '', value: '', unit: '', condition: '未注明', ref_low: '', ref_high: '', source_index: null, source: '', original: '人工补充项目', existing: false })
}
async function save() {
  if (!canSave.value || !data.value) return
  saving.value = true; error.value = ''
  try {
    const result = await props.request(base + '/confirm', { method: editing.value ? 'PUT' : 'POST', body: JSON.stringify({
      revision: data.value.revision, report_date: reportDate.value, confirmed: true,
      items: selected.value.map(row => ({ code: row.code, value: Number(row.value), unit: row.unit, condition: row.condition.trim(),
        ref_low: row.ref_low === '' ? null : Number(row.ref_low), ref_high: row.ref_high === '' ? null : Number(row.ref_high), source_index: row.source_index, record_id: row.record_id })),
    }) })
    data.value.confirmation = result.confirmation
    editing.value = false
    savedState.value = reviewState.value
    await load()
    await nextTick()
    fieldsElement.value?.scrollTo({ top: 0 })
    emit('saved')
  } catch (e) { error.value = (e as Error).message }
  finally { saving.value = false }
}
onMounted(load)
</script>

<template>
  <div class="modal-backdrop report-review-backdrop" @click.self="closeReview" @keydown.esc.stop.prevent="closeReview">
    <section class="report-review" role="dialog" aria-modal="true" aria-label="报告指标校对">
      <header class="review-header"><div><h2>{{ completed ? '已确认入档' : '校对报告指标' }}</h2><p>{{ memberName }} · {{ reportName }}</p></div><button class="icon-btn" aria-label="关闭指标校对" :disabled="saving" @click="closeReview"><X :size="23" /></button></header>
      <nav class="review-mobile-tabs" aria-label="校对视图"><button v-for="tab in ['校对', '原件']" :key="tab" :class="{ active: mobileTab === tab }" @click="mobileTab = tab">{{ tab === '校对' && completed ? '入档结果' : tab }}</button></nav>
      <div class="review-body">
        <aside class="review-original" :class="{ 'mobile-hidden': mobileTab !== '原件' }"><a :href="originalUrl" target="_blank" rel="noopener"><ExternalLink :size="15" />打开完整原件</a><img v-if="mime.startsWith('image/')" :src="originalUrl" :alt="reportName"><iframe v-else-if="!androidHost" :src="originalUrl" title="校对报告 PDF 原件"></iframe><p>对照原件上的项目、数值、单位和参考范围。</p></aside>
        <div ref="fieldsElement" class="review-fields" :class="{ 'mobile-hidden': mobileTab !== '校对' }">
          <p v-if="loading" class="empty" role="status">正在读取指标候选…</p>
          <p v-if="error" class="error" role="alert">{{ error }}</p>
          <button v-if="error && data && !completed" class="secondary" :disabled="saving" @click="load">重新读取候选（重置本页修改）</button>
          <button v-if="!loading && !data" class="secondary" @click="load"><RotateCw :size="16" />重新加载</button>
          <template v-if="data && !loading">
            <template v-if="completed">
              <div class="review-receipt"><FileCheck2 :size="30" /><div><h3>{{ completed.records.length }} 项指标已保存</h3><p>{{ completed.report_date }} · 已关联本报告原件</p><small>只有日期的报告按当天归档，不补写测量时刻。</small></div></div>
              <div v-for="record in completed.records" :key="record.id" class="review-saved-record"><div><b>{{ catalog[record.code]?.name }}</b><small>{{ record.condition }} · 记录 #{{ record.id }}</small><small v-if="originalMeasurements.has(record.id) && originalMeasurements.get(record.id)">原件 {{ originalMeasurements.get(record.id)?.value }} {{ originalMeasurements.get(record.id)?.unit }}</small></div><strong>{{ Number(record.value.toPrecision(7)) }} <small>{{ catalog[record.code]?.unit || '比值' }}</small></strong><span>{{ rangeFlag(record) }}</span><button class="text-link" @click="emit('trend', record.code, record.condition)"><Activity :size="15" />查看趋势</button></div>
              <p class="review-note">这些指标已经计入健康记录和趋势。同一报告再次提交不会重复保存。再次识别原件也不会覆盖已确认数值。</p>
              <p class="review-note">后续解读会优先使用已确认指标。旧对话中的解读保留原内容，可重新分析获取更新。</p>
              <button class="secondary wide" @click="emit('analyze')">让小康分析已确认指标</button>
              <button v-if="canWrite" class="secondary wide" :disabled="saving" @click="startCorrection">修正历史指标</button>
            </template>
            <template v-else>
              <div v-if="data.duplicate" class="review-duplicate"><b>当前成员已有相同原件</b><p>{{ data.duplicate.name }} · 报告 #{{ data.duplicate.id }}{{ data.duplicate.confirmed ? ' · 已确认入档' : '' }}</p><button class="text-link" @click="emit('duplicate', data.duplicate.id)">查看已有报告</button></div>
              <p v-if="!ready" class="review-note">请等待报告识别与解读完成后再确认入档。</p>
              <label class="review-date">本次检查／报告日期<input v-model="reportDate" type="date" :max="today" :disabled="saving || !canWrite" required></label>
              <p class="review-note">质量合格的 OCR 指标已可直接用于 AI 分析与健康趋势，无需先逐项确认。可在这里核对并修正{{ memberName }}的报告；未注明空腹条件的“葡萄糖”保留为独立项目。</p>
              <button class="secondary wide" @click="runAfterReview(() => emit('analyze'))">让小康解读报告</button>
              <p v-for="state in data.data_states?.filter(item => item.issues.length)" :key="state.source_index" class="review-note">{{ data.candidates[state.source_index]?.name }}：{{ state.issues.join('；') }}</p>
              <p v-if="data.existing_records.length" class="review-note">本报告已有 {{ data.existing_records.length }} 项录入记录，对应项目已取消勾选。</p>
              <button v-if="data.existing_records.length && !editing && canWrite" class="secondary wide" @click="startCorrection">修正已有记录</button>
              <fieldset v-for="(row, index) in rows" :key="row.key" class="review-row" :class="{ excluded: !row.selected }" :disabled="saving || !canWrite || !ready">
                <div class="review-row-top"><label><input v-model="row.selected" type="checkbox" :disabled="row.existing" :aria-label="'选择指标 ' + (catalog[row.code]?.name || index + 1)"><b>{{ catalog[row.code]?.name || '待选择项目' }}</b></label><small>{{ row.existing ? '已有记录' : row.source_index === null ? '人工补充' : 'OCR 候选' }}</small></div>
                <details class="review-source"><summary>{{ row.original }}</summary><p>{{ row.source || '请对照原件补充，保存后仍会关联这份报告。' }}</p></details>
                <div class="review-row-grid"><label>指标项目<select v-model="row.code" :aria-label="'指标项目 ' + (index + 1)" @change="selectCode(row)"><option value="">请选择</option><option v-for="(item, code) in catalog" :key="code" :value="code">{{ item.name }}（{{ item.unit || '比值' }}）</option></select></label><label>结果<input v-model="row.value" type="text" inputmode="decimal" :aria-label="'结果 ' + (index + 1)"></label><label>单位<input v-model="row.unit" :aria-label="'单位 ' + (index + 1)" :placeholder="catalog[row.code]?.unit || '无单位／比值'"><small v-if="row.code">项目单位 {{ catalog[row.code]?.unit || '无单位／比值' }}</small></label><label>测量条件<select v-model="row.condition" :aria-label="'测量条件 ' + (index + 1)"><option>未注明</option><option>空腹</option><option>餐后2小时</option><option>随机</option><option>晨起</option><option>静息</option></select></label><label>参考下限<input v-model="row.ref_low" type="number" min="0" step="any" :aria-label="'参考下限 ' + (index + 1)" placeholder="可留空"></label><label>参考上限<input v-model="row.ref_high" type="number" min="0" step="any" :aria-label="'参考上限 ' + (index + 1)" placeholder="可留空"></label></div>
                <p v-if="row.selected && problem(row)" class="review-row-error">{{ problem(row) }}</p>
                <p v-else-if="conversion(row)" class="review-note">统一单位后保存为 {{ conversion(row) }}</p>
              </fieldset>
              <p v-if="!rows.length" class="review-note">暂未找到完整的指标候选，可以对照原件手动补充。</p>
              <button v-if="canWrite && ready" class="secondary wide" :disabled="saving" @click="addRow"><Plus :size="17" />补充漏识别的项目</button>
              <label v-if="canWrite" class="review-ack"><input v-model="acknowledged" type="checkbox" :disabled="saving"><span>我已核对所属成员、日期及所选指标，确认保存到健康档案。</span></label>
            </template>
          </template>
        </div>
      </div>
      <footer class="review-footer"><template v-if="!completed"><span>已选 {{ selected.length }} 项<small v-if="invalid">还有项目需要核对</small></span><button v-if="canWrite" class="primary" :disabled="!canSave" @click="save"><Check :size="17" />{{ saving ? '保存中…' : `确认入档 ${selected.length} 项` }}</button><button v-else class="secondary" @click="emit('close')">关闭</button></template><button v-else class="primary wide" @click="emit('close')">完成</button></footer>
    </section>
  </div>
  <dialog ref="discardDialog" class="modal" aria-label="未保存的校对修改" @cancel.prevent="finishDiscard(false)">
    <h2>校对内容还没保存</h2>
    <p>离开后会丢弃本次修改。</p>
    <div class="actions">
      <button class="primary" autofocus @click="finishDiscard(false)">继续编辑</button>
      <button class="secondary" @click="finishDiscard(true)">放弃修改</button>
    </div>
  </dialog>
</template>
