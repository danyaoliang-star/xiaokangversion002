<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { FileText, ImagePlus, ChevronRight, X, CalendarDays, RotateCw, ExternalLink, Search, FolderHeart, Trash2 } from 'lucide-vue-next'
import ReportReview from './ReportReview.vue'
import { reportTitle, reportTitleSource } from '../report-labels'

export type MedicalReport = {
  id: number
  name: string
  test_name?: string
  test_name_source?: string
  test_name_evidence?: string[]
  status: string
  mime: string
  created_at: string
  report_date: string | null
  date_source: string
  date_candidates: { date: string; label: string; page: number; snippet: string }[]
  ocr_status: string
  ocr_error: string
  revision: number
  ocr_text?: string
  indicators?: { name: string; value: string; unit: string; reference: string; flag: string; source: string }[]
}
const props = defineProps<{
  reports: MedicalReport[]
  memberId: number
  memberName: string
  canWrite: boolean
  openId?: number | null
  request: (path: string, options?: RequestInit) => Promise<any>
}>()
const emit = defineEmits<{ refresh: []; upload: []; record: [report: MedicalReport]; analyze: [reportId: number]; confirmed: []; trend: [code: string, condition: string] }>()
const reviewing = ref(false)
const review = ref<InstanceType<typeof ReportReview>>()
const query = ref('')
const sort = ref('newest')
const detail = ref<MedicalReport | null>(null)
const selectedDate = ref('')
const selectedName = ref('')
const busy = ref(false)
const error = ref('')
const missingImages = ref(new Set<string>())
const pendingDelete = ref<MedicalReport | null>(null)
const showTrash = ref(false)
const trash = ref<MedicalReport[]>([])
const notice = ref('')
function confirmLeavingReview(next: () => void) {
  return review.value?.confirmLeaving(next) ?? false
}
function closeDetail() {
  if (!busy.value) detail.value = null
}
function handleBack() {
  if (pendingDelete.value) {
    if (!busy.value) pendingDelete.value = null
  } else if (reviewing.value) review.value?.closeReview()
  else if (detail.value) closeDetail()
  else if (showTrash.value) void toggleTrash()
  else return false
  return true
}
defineExpose({ confirmLeavingReview, handleBack })
async function toggleTrash() {
  showTrash.value = !showTrash.value
  error.value = ''
  if (showTrash.value) await loadTrash()
}
async function loadTrash() {
  const id = props.memberId
  try {
    const rows = await props.request(`/members/${id}/reports?trash=true`)
    if (id === props.memberId) trash.value = rows
  } catch (e) { error.value = (e as Error).message }
}
async function deleteReport() {
  const report = pendingDelete.value
  if (!report || busy.value || !props.canWrite) return
  const id = props.memberId
  busy.value = true; error.value = ''
  try {
    await props.request(`/members/${id}/reports/${report.id}`, { method: 'DELETE' })
    if (id !== props.memberId) return
    pendingDelete.value = null; detail.value = null; reviewing.value = false
    notice.value = '报告已移入回收站'
    emit('refresh')
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
async function restoreReport(report: MedicalReport) {
  if (busy.value || !props.canWrite) return
  const id = props.memberId
  busy.value = true; error.value = ''
  try {
    await props.request(`/members/${id}/reports/${report.id}/restore`, { method: 'POST' })
    if (id !== props.memberId) return
    await loadTrash(); emit('refresh'); notice.value = '报告已恢复到病历夹'
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
const today = new Date().toLocaleDateString('sv-SE')
const datedCount = computed(() => props.reports.filter(r => r.report_date).length)
const pendingCount = computed(() => props.reports.filter(r => ['queued', 'processing', 'analyzing'].includes(r.ocr_status)).length)
const groups = computed(() => {
  const search = query.value.trim().toLowerCase()
  const rows = props.reports.filter(r => [r.name, r.test_name || ''].some(value => value.toLowerCase().includes(search))).slice()
  rows.sort((a, b) => {
    if (!a.report_date && b.report_date) return 1
    if (a.report_date && !b.report_date) return -1
    const dates = (a.report_date || '').localeCompare(b.report_date || '')
    return (sort.value === 'newest' ? -dates : dates) || b.created_at.localeCompare(a.created_at) || b.id - a.id
  })
  const grouped = new Map<string, MedicalReport[]>()
  for (const row of rows) {
    const key = row.report_date?.slice(0, 7) || '待确认日期'
    if (!grouped.has(key)) grouped.set(key, [])
    grouped.get(key)!.push(row)
  }
  return [...grouped].map(([month, items]) => ({ month: month === '待确认日期' ? month : month.replace('-', ' 年 ') + ' 月', items }))
})
function status(report: MedicalReport) {
  if (report.ocr_status === 'queued') return '等待识别'
  if (report.ocr_status === 'processing') return '正在识别'
  if (report.ocr_status === 'analyzing') return '小康正在解读'
  if (report.status === '已确认入档') return '已确认入档'
  if (report.date_source === 'manual') return '日期已确认'
  if (report.ocr_status === 'failed') return '识别失败'
  return report.report_date ? 'OCR 日期 · 可核对' : '日期待确认'
}
function imageUrl(report: MedicalReport) {
  const suffix = report.ocr_status === 'done' || report.mime === 'application/pdf' ? 'thumbnail' : 'file'
  return `/api/v1/members/${props.memberId}/reports/${report.id}/${suffix}`
}
function imageKey(report: MedicalReport) { return props.memberId + ':' + report.id + ':' + report.ocr_status }
async function openExisting(id: number) {
  const report = props.reports.find(report => report.id === id)
  if (!report) return
  reviewing.value = false
  await open(report)
}
async function open(report: MedicalReport) {
  const id = props.memberId
  busy.value = true; error.value = ''
  try {
    const result = await props.request(`/members/${id}/reports/${report.id}`)
    if (id !== props.memberId) return
    detail.value = result
    selectedDate.value = result.report_date || ''
    selectedName.value = result.test_name || ''
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
async function saveName() {
  if (!detail.value || !selectedName.value.trim()) return
  busy.value = true; error.value = ''
  try {
    detail.value = await props.request(`/members/${props.memberId}/reports/${detail.value.id}/test-name`, {
      method: 'PATCH', body: JSON.stringify({ test_name: selectedName.value.trim(), revision: detail.value.revision }),
    })
    selectedName.value = detail.value?.test_name || ''
    emit('refresh')
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
async function saveDate() {
  if (!detail.value) return
  busy.value = true; error.value = ''
  try {
    detail.value = await props.request(`/members/${props.memberId}/reports/${detail.value.id}/date`, {
      method: 'PATCH', body: JSON.stringify({ report_date: selectedDate.value, revision: detail.value.revision }),
    })
    if (detail.value?.status === '已确认入档') emit('confirmed')
    emit('refresh')
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
async function retry() {
  if (!detail.value) return
  busy.value = true; error.value = ''
  try {
    detail.value = await props.request(`/members/${props.memberId}/reports/${detail.value.id}/retry`, { method: 'POST' })
    emit('refresh')
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
watch(() => props.memberId, () => { detail.value = null; reviewing.value = false; query.value = ''; error.value = ''; pendingDelete.value = null; showTrash.value = false; trash.value = []; notice.value = '' })
watch(() => props.openId, id => { if (id) void openExisting(id) }, { immediate: true })
watch(() => props.reports, async reports => {
  if (!detail.value || busy.value) return
  const updated = reports.find(r => r.id === detail.value?.id)
  if (updated && updated.revision !== detail.value.revision) {
    const draft = selectedDate.value
    const edited = draft !== (detail.value.report_date || '')
    const nameDraft = selectedName.value
    const nameEdited = nameDraft !== (detail.value.test_name || '')
    await open(updated)
    if (edited) selectedDate.value = draft
    if (nameEdited) selectedName.value = nameDraft
  }
})
</script>

<template>
  <section class="medical-folder">
    <div class="folder-heading"><span class="folder-symbol"><FolderHeart :size="25" /></span><div><h2>{{ memberName }}的病历夹</h2><p>{{ reports.length }} 份资料 · {{ datedCount }} 份已有报告日期</p></div><button v-if="canWrite" class="icon-btn" aria-label="上传到病历夹" @click="emit('upload')"><ImagePlus :size="24" /></button></div>
    <p v-if="pendingCount" class="folder-progress" role="status"><RotateCw :size="14" />{{ pendingCount }} 份资料正在识别，日期结果将自动更新</p>
    <button v-if="canWrite" class="text-link folder-trash-toggle" :disabled="busy" @click="toggleTrash">{{ showTrash ? '返回病历夹' : '回收站' }}</button><p v-if="notice" class="message success" role="status">{{ notice }}</p><section v-if="showTrash" class="folder-trash"><h3>回收站</h3><p class="muted">恢复后，报告会按原日期回到病历夹。</p><article v-for="report in trash" :key="report.id"><div><b>{{ reportTitle(report) }}</b><p>{{ report.report_date || '日期待确认' }}</p></div><button class="secondary" :disabled="busy" @click="restoreReport(report)">恢复</button></article><p v-if="!trash.length" class="empty">回收站为空</p></section><div v-if="reports.length && !showTrash" class="folder-toolbar"><label class="folder-search"><Search :size="15" /><input v-model="query" placeholder="搜索检测项目或文件名" aria-label="搜索报告名称"></label><select v-model="sort" aria-label="病历排序"><option value="newest">由新到旧</option><option value="oldest">由旧到新</option></select></div>
    <p v-if="error && !detail" class="error" role="alert">{{ error }}</p>
    <div v-if="!reports.length && !showTrash" class="folder-empty"><FileText :size="35" /><h3>把就医资料收在一起</h3><p>上传报告图片或 PDF，小康会识别报告日期，按时间归档到{{ memberName }}的病历夹。</p><button v-if="canWrite" class="primary" @click="emit('upload')"><ImagePlus :size="17" />上传第一份报告</button></div>
    <p v-if="reports.length && !showTrash" class="folder-sort-hint">按报告日期排序 · 未识别日期的资料单独待确认</p>
    <section v-for="group in (showTrash ? [] : groups)" :key="group.month" class="folder-month"><h3><CalendarDays :size="14" />{{ group.month }}<span>{{ group.items.length }} 份</span></h3><div class="folder-image-grid"><div v-for="report in group.items" :key="report.id" class="folder-report-entry"><button class="folder-report" :disabled="busy" @click="open(report)"><div class="report-cover"><img v-if="!missingImages.has(imageKey(report))" :src="imageUrl(report)" :alt="report.name" loading="lazy" @error="missingImages.add(imageKey(report))"><FileText v-else :size="35" /><span v-if="report.mime === 'application/pdf'" class="file-type">PDF</span></div><div class="report-caption"><time>{{ report.report_date || '日期待确认' }}</time><strong class="report-test-name" :title="reportTitle(report)">{{ reportTitle(report) }}</strong><span class="report-name-source">{{ reportTitleSource(report) }}</span><b :title="report.name">{{ report.name }}</b><small>{{ status(report) }}<ChevronRight :size="12" /></small></div></button><button v-if="canWrite" class="folder-delete" :aria-label="'删除' + reportTitle(report)" :disabled="busy" @click="pendingDelete = report; error = ''"><Trash2 :size="17" /></button></div></div></section>
    <p v-if="!showTrash && reports.length && !groups.length" class="empty">没有找到匹配的报告</p>
    <div v-if="detail && !reviewing" class="modal-backdrop" @click.self="closeDetail"><section class="modal report-detail" role="dialog" aria-modal="true" aria-label="病历报告详情"><div class="section-heading"><h2>报告详情</h2><button class="icon-btn" aria-label="关闭报告详情" :disabled="busy" @click="closeDetail"><X :size="22" /></button></div><h3 class="detail-test-name">{{ reportTitle(detail) }}</h3><p class="detail-test-source">{{ reportTitleSource(detail) }}</p><p class="detail-filename">原文件：{{ detail.name }}</p><a class="report-original-link" :href="`/api/v1/members/${memberId}/reports/${detail.id}/file`" target="_blank" rel="noopener"><ExternalLink :size="14" />打开完整原件</a><img v-if="detail.mime.startsWith('image/')" class="detail-image" :src="`/api/v1/members/${memberId}/reports/${detail.id}/file`" :alt="detail.name"><iframe v-else class="detail-pdf" :src="`/api/v1/members/${memberId}/reports/${detail.id}/file`" title="报告 PDF 原件"></iframe>
      <div class="detail-status"><b>{{ status(detail) }}</b><small>上传于 {{ detail.created_at.slice(0, 16).replace('T', ' ') }}</small></div>
      <p v-if="detail.ocr_error" class="error">{{ detail.ocr_error }}</p>
      <form v-if="canWrite" class="report-name-form" @submit.prevent="saveName"><label>检测名称备注<input v-model="selectedName" aria-label="检测名称备注" maxlength="80" placeholder="例如：肝功能、血脂检测" :disabled="busy" required></label><p>用于病历夹显示和查找，可对照报告修改。手动备注后，重新识别也会保留。</p><button class="secondary wide" :disabled="busy || !selectedName.trim()">保存检测备注</button></form>
      <section v-if="detail.indicators?.length" class="recognized-indicators"><h3>已识别 {{ detail.indicators.length }} 个指标</h3><p>质量合格的识别结果已可用于 AI 解读和历史趋势；可随时核对并修正。</p><div class="table-wrap"><table><thead><tr><th>项目</th><th>结果</th><th>报告参考范围</th></tr></thead><tbody><tr v-for="(item, index) in detail.indicators" :key="index" :title="item.source"><td>{{ item.name }}</td><td>{{ item.value }} {{ item.unit }}<small class="block">{{ item.flag }}</small></td><td>{{ item.reference || '未提供' }}</td></tr></tbody></table></div></section>
      <button v-if="detail.ocr_status === 'done'" class="primary wide review-entry" @click="reviewing = true">{{ detail.status === '已确认入档' ? '查看已入档指标' : '校对并批量入档' }}</button>
      <button v-if="detail.ocr_status === 'done'" class="secondary wide" @click="emit('analyze', detail.id); detail = null">让小康分析这份报告</button>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <form v-if="canWrite" class="date-confirm-form" @submit.prevent="saveDate"><label>报告日期<input v-model="selectedDate" type="date" :max="today" required></label><p>核对报告上的日期，确认后会立即调整归档位置。{{ detail.status === '已确认入档' ? '这份报告批量入档的指标日期也会同步更新。' : '' }}</p><div v-if="detail.date_candidates.length" class="date-candidates"><button v-for="candidate in detail.date_candidates" :key="candidate.date" type="button" :class="{ chosen: selectedDate === candidate.date }" :title="candidate.snippet" @click="selectedDate = candidate.date">{{ candidate.date }}<small>{{ candidate.label }} · 第 {{ candidate.page }} 页</small></button></div><button class="primary wide" :disabled="busy || !selectedDate">确认报告日期</button></form>
      <div class="detail-actions"><button v-if="canWrite" class="secondary" :disabled="busy || ['queued', 'processing', 'analyzing'].includes(detail.ocr_status)" @click="retry"><RotateCw :size="14" />重新识别</button><button v-if="canWrite" class="secondary" @click="emit('record', detail); detail = null">录入指标</button></div>
      <button v-if="canWrite" class="folder-delete-detail" :disabled="busy" @click="pendingDelete = detail; error = ''"><Trash2 :size="16" />删除报告</button><details v-if="detail.ocr_text" class="recognized-text"><summary>查看识别原文</summary><pre>{{ detail.ocr_text }}</pre></details>
    </section></div>
    <div v-if="pendingDelete" class="modal-backdrop report-delete-backdrop"><section class="modal report-delete-confirm" role="dialog" aria-modal="true" aria-label="删除报告确认"><h2>删除这份报告？</h2><p>{{ reportTitle(pendingDelete) }}</p><p class="muted">报告将移入回收站，可随时恢复。已入档指标及其来源原件会继续保存在健康记录中。</p><p v-if="error" class="error" role="alert">{{ error }}</p><div class="actions"><button class="secondary" :disabled="busy" @click="pendingDelete = null">取消</button><button class="folder-delete-confirm-button" :disabled="busy" @click="deleteReport">{{ busy ? '正在删除…' : '确认删除' }}</button></div></section></div>
    <ReportReview ref="review" v-if="reviewing && detail" :key="memberId + ':' + detail.id" :member-id="memberId" :member-name="memberName" :report-id="detail.id" :report-name="detail.name" :mime="detail.mime" :can-write="canWrite" :request="request" @close="reviewing = false" @saved="emit('confirmed')" @trend="(code, condition) => { reviewing = false; detail = null; emit('trend', code, condition) }" @duplicate="openExisting" @analyze="reviewing = false; emit('analyze', detail.id); detail = null" />
  </section>
</template>
