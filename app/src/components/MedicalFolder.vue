<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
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
  ocr_engine?: 'local' | 'deepseek' | null
  vision_ocr_status?: 'idle' | 'queued' | 'processing' | 'done' | 'failed'
  vision_ocr_error?: string
  vision_ocr_available?: boolean
  purge_block_reason?: string | null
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
const pendingPurge = ref<MedicalReport | null>(null)
const purgeDialog = ref<HTMLDialogElement>()
const visionDialog = ref<HTMLDialogElement>()
const visionTarget = ref<MedicalReport | null>(null)
const visionError = ref('')
const showTrash = ref(false)
const trash = ref<MedicalReport[]>([])
const trashLoading = ref(false)
const notice = ref('')
function confirmLeavingReview(next: () => void) {
  return review.value?.confirmLeaving(next) ?? false
}
function closeDetail() {
  if (!busy.value) detail.value = null
}
function handleBack() {
  if (pendingPurge.value) {
    if (!busy.value) pendingPurge.value = null
  } else if (pendingDelete.value) {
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
  trashLoading.value = true
  try {
    const rows = await props.request(`/members/${id}/reports?trash=true`)
    if (id === props.memberId) trash.value = rows
  } catch (e) { if (id === props.memberId) error.value = (e as Error).message }
  finally { if (id === props.memberId) trashLoading.value = false }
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
async function askPurge(report: MedicalReport) {
  pendingPurge.value = report
  error.value = ''
  await nextTick()
  purgeDialog.value?.showModal()
}
function cancelPurge() {
  if (!busy.value) pendingPurge.value = null
}
async function purgeReport() {
  const report = pendingPurge.value
  if (!report || report.purge_block_reason || busy.value || !props.canWrite) return
  const id = props.memberId
  busy.value = true; error.value = ''
  try {
    const result = await props.request(`/members/${id}/reports/${report.id}/purge`, { method: 'DELETE' })
    if (id !== props.memberId) return
    pendingPurge.value = null
    trash.value = trash.value.filter(row => row.id !== report.id)
    notice.value = result.cleanup_pending ? '报告已删除，原件正在等待后台清理。' : '报告和原件已彻底删除。'
    emit('refresh')
  } catch (e) {
    if (id !== props.memberId) return
    error.value = (e as Error).message
    if ((e as { status?: number }).status === 409) {
      const reason = error.value
      await loadTrash()
      if (id === props.memberId) {
        pendingPurge.value = trash.value.find(row => row.id === report.id) || null
        error.value = reason
      }
    }
  } finally { busy.value = false }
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
  if (report.vision_ocr_status === 'queued') return '等待云端识别'
  if (report.vision_ocr_status === 'processing') return '云端识别中'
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
async function askVisionOcr() {
  if (!detail.value?.vision_ocr_available || busy.value || !props.canWrite || !['done', 'failed'].includes(detail.value.ocr_status)) return
  visionTarget.value = detail.value
  visionError.value = ''
  await nextTick()
  visionDialog.value?.showModal()
}
function closeVisionDialog() {
  if (!busy.value) visionTarget.value = null
}
async function confirmVisionOcr() {
  const target = visionTarget.value
  if (!target || busy.value || !props.canWrite || detail.value?.id !== target.id) return
  const member = props.memberId
  busy.value = true; visionError.value = ''
  try {
    const updated = await props.request(`/members/${member}/reports/${target.id}/vision-ocr`, {
      method: 'POST', body: JSON.stringify({ confirmed: true, destination: 'https://api.deepseek.com', revision: target.revision }),
    })
    if (props.memberId !== member || detail.value?.id !== target.id) return
    detail.value = updated
    visionTarget.value = null
    emit('refresh')
  } catch (e) {
    if (props.memberId === member) visionError.value = (e as Error).message
  } finally { busy.value = false }
}
watch(() => props.memberId, () => { detail.value = null; reviewing.value = false; query.value = ''; error.value = ''; pendingDelete.value = null; pendingPurge.value = null; visionTarget.value = null; showTrash.value = false; trash.value = []; trashLoading.value = false; notice.value = '' })
watch(() => props.openId, id => { if (id) void openExisting(id) }, { immediate: true })
watch(() => props.reports, async reports => {
  if (!detail.value || busy.value) return
  const updated = reports.find(r => r.id === detail.value?.id)
  if (updated && (updated.revision !== detail.value.revision || updated.vision_ocr_status !== detail.value.vision_ocr_status)) {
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
    <small v-if="canWrite && !showTrash" class="muted">选择报告后，原图将上传至云端识别。</small>
    <p v-if="pendingCount" class="folder-progress" role="status"><RotateCw :size="14" />{{ pendingCount }} 份资料正在识别，日期结果将自动更新</p>
    <button v-if="canWrite" class="text-link folder-trash-toggle" :disabled="busy" @click="toggleTrash">{{ showTrash ? '返回病历夹' : '回收站' }}</button>
    <p v-if="notice" class="message success" role="status">{{ notice }}</p>
    <section v-if="showTrash" class="folder-trash">
      <div class="folder-trash-header"><h3>回收站</h3><button class="text-link" type="button" :disabled="busy || trashLoading" @click="loadTrash">刷新</button></div>
      <article v-for="report in trash" :key="report.id">
        <div class="folder-trash-details">
          <b>{{ reportTitle(report) }}</b>
          <p>{{ report.report_date || '日期待确认' }} · {{ report.name }}</p>
          <p v-if="report.purge_block_reason" class="folder-trash-reason">{{ report.purge_block_reason }}</p>
        </div>
        <div class="folder-trash-actions">
          <button class="secondary" :disabled="busy || trashLoading" @click="restoreReport(report)">恢复</button>
          <button v-if="!report.purge_block_reason" class="folder-trash-purge" :disabled="busy || trashLoading" @click="askPurge(report)">彻底删除</button>
        </div>
      </article>
      <p v-if="trashLoading" class="empty" role="status">正在读取回收站…</p>
      <p v-else-if="!trash.length && !error" class="empty">回收站为空</p>
    </section>
    <div v-if="reports.length && !showTrash" class="folder-toolbar"><label class="folder-search"><Search :size="15" /><input v-model="query" placeholder="搜索检测项目或文件名" aria-label="搜索报告名称"></label><select v-model="sort" aria-label="病历排序"><option value="newest">由新到旧</option><option value="oldest">由旧到新</option></select></div>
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
      <p v-if="detail.vision_ocr_status === 'queued' || detail.vision_ocr_status === 'processing'" class="folder-progress" role="status">{{ status(detail) }}，识别结果会自动刷新。</p>
      <p v-if="detail.vision_ocr_error" class="error" role="status">{{ detail.vision_ocr_error }}{{ detail.ocr_status === 'done' ? '原识别结果仍可查看。' : '' }}</p>
      <p v-if="detail.ocr_engine === 'deepseek' && detail.ocr_status === 'done'" class="muted">当前候选来自 DeepSeek 云端识别，请对照原件核对。</p>
      <div class="detail-actions">
        <button v-if="canWrite && detail.vision_ocr_available" class="secondary" :disabled="busy || !['done', 'failed'].includes(detail.ocr_status)" @click="askVisionOcr"><RotateCw :size="14" />{{ detail.ocr_engine === 'deepseek' || detail.vision_ocr_status === 'failed' ? '用 DeepSeek 重新识别' : '用 DeepSeek 识别' }}</button>
        <button v-if="canWrite" class="secondary" @click="emit('record', detail); detail = null">录入指标</button>
      </div>
      <button v-if="canWrite" class="folder-delete-detail" :disabled="busy" @click="pendingDelete = detail; error = ''"><Trash2 :size="16" />删除报告</button><details v-if="detail.ocr_text" class="recognized-text"><summary>查看识别原文</summary><pre>{{ detail.ocr_text }}</pre></details>
    </section></div>
    <div v-if="pendingDelete" class="modal-backdrop report-delete-backdrop"><section class="modal report-delete-confirm" role="dialog" aria-modal="true" aria-label="删除报告确认"><h2>删除这份报告？</h2><p>{{ reportTitle(pendingDelete) }}</p><p class="muted">报告将移入回收站，可随时恢复。已入档指标及其来源原件会继续保存在健康记录中。</p><p v-if="error" class="error" role="alert">{{ error }}</p><div class="actions"><button class="secondary" :disabled="busy" @click="pendingDelete = null">取消</button><button class="folder-delete-confirm-button" :disabled="busy" @click="deleteReport">{{ busy ? '正在删除…' : '确认删除' }}</button></div></section></div>
    <dialog v-if="pendingPurge" ref="purgeDialog" class="modal report-delete-confirm" aria-labelledby="report-purge-heading" @cancel.prevent="cancelPurge">
      <h2 id="report-purge-heading">彻底删除这份报告？</h2>
      <p>{{ reportTitle(pendingPurge) }} · {{ pendingPurge.name }}</p>
      <p class="muted">原件、缩略图和识别结果将被删除，无法恢复。已有的聊天问答文字仍会保留。</p>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="actions"><button class="secondary" :disabled="busy" autofocus @click="cancelPurge">取消</button><button class="folder-delete-confirm-button" :disabled="busy || !!pendingPurge.purge_block_reason" @click="purgeReport">{{ busy ? '正在删除…' : '确认彻底删除' }}</button></div>
    </dialog>
    <dialog v-if="visionTarget" ref="visionDialog" class="modal report-delete-confirm" aria-labelledby="vision-ocr-heading" @cancel.prevent="closeVisionDialog">
      <h2 id="vision-ocr-heading">将这份报告发送给 DeepSeek？</h2>
      <p>{{ reportTitle(visionTarget) }} · {{ visionTarget.name }}</p>
      <p class="muted">将发送这份报告的页面图片（PDF 会逐页转成图片）。原图可能包含姓名和检验结果，调用按 DeepSeek API 计费。</p>
      <p class="muted">只提取识别候选。已入档指标会保留。</p>
      <p v-if="visionError" class="error" role="alert">{{ visionError }}</p>
      <div class="actions"><button type="button" class="secondary" :disabled="busy" autofocus @click="closeVisionDialog">取消</button><button type="button" class="primary" :disabled="busy" @click="confirmVisionOcr">{{ busy ? '正在提交…' : '确认发送并识别' }}</button></div>
    </dialog>
    <ReportReview ref="review" v-if="reviewing && detail" :key="memberId + ':' + detail.id" :member-id="memberId" :member-name="memberName" :report-id="detail.id" :report-name="detail.name" :mime="detail.mime" :can-write="canWrite" :request="request" @close="reviewing = false" @saved="emit('confirmed')" @trend="(code, condition) => { reviewing = false; detail = null; emit('trend', code, condition) }" @duplicate="openExisting" @analyze="reviewing = false; emit('analyze', detail.id); detail = null" />
  </section>
</template>
