<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import MarkdownMessage from './MarkdownMessage.vue'
import { ArrowUp, Plus, MessageCircle, FileHeart, FileText, Activity, CalendarCheck, HeartPulse, Menu, ChevronDown, X, Square, SquarePen, Search, Pencil, Check, Copy, ImagePlus } from 'lucide-vue-next'
import type { MedicalReport } from './MedicalFolder.vue'
import MemberAvatar from './MemberAvatar.vue'
import { reportTitle } from '../report-labels'
import { chatStreamType, createReplyReveal, readChatReply, type ReportStage } from '../chat-stream'

type Attachment = { report_id: number; name: string; mime: string; url: string }
type KnowledgeSource = { id: string; title: string; summary: string; excerpt?: string; excerpt_kind?: 'original' | 'summary'; publisher: string; url: string; source_url?: string; section: string; chapter_path?: string; audience: string; version: string; document?: string; page?: string; physical_page?: number; printed_page?: string; local_pdf_url?: string | null; published_on?: string; published_year?: number; applicability?: string; rights?: string }
type ReportSource = { id: string; report_id: number; date: string | null }
type AutoAnalysis = 'recognizing' | 'queued' | 'processing' | 'blocked' | 'stopped' | 'failed'
type Message = { id: number; role: 'user' | 'assistant'; content: string; mode?: string; evidence_origin?: 'pasted_report'; knowledge_mode?: 'hybrid' | 'lexical'; knowledge_notice?: string; incomplete?: string; analysis_status?: 'failed'; failure_message?: string; trace_id?: string; report_id?: number; report_ids?: number[]; report_comparison?: string; created_at?: string | null; attachments?: Attachment[]; knowledge_sources?: KnowledgeSource[]; report_sources?: ReportSource[]; uploading?: boolean; upload_receipt?: boolean; auto_analysis?: AutoAnalysis; auto_analysis_note?: string; memory_proposal?: { content: string; too_long: boolean; saved: boolean; state: string | null } }
type Chat = { id: number; title: string; created_at: string; updated_at: string }
const props = defineProps<{
  memberId: number
  memberName: string
  memberRelation?: string
  loading: boolean
  canRead: boolean
  canWrite: boolean
  reports: MedicalReport[]
  requestedReport: number | null
  request: (path: string, options?: RequestInit) => Promise<any>
  requestResponse: (path: string, options?: RequestInit) => Promise<Response>
}>()
const emit = defineEmits<{
  navigate: [page: string]
  members: []
  record: []
  uploaded: []
  analyzed: []
  openReport: [id: number]
}>()
const messages = ref<Message[]>([])
function reportFailure(message: Message) {
  if (message.role !== 'assistant' || message.mode !== 'archive') return
  const local = message.content.startsWith('AI 解读未完成')
  if (message.analysis_status !== 'failed' && !local && !message.content.startsWith('以下是基础 OCR 结果，完整医学解读尚未生成。')) return
  const [body, reason] = message.content.split('\n\n医学解读未完成：')
  let details = body?.split('\n\n').slice(1).join('\n\n') || ''
  let comparison = message.report_comparison
  if (details.startsWith('### 一起看这几份报告')) {
    const boundary = details.indexOf('\n\n### 报告 #')
    comparison = boundary === -1 ? details : details.slice(0, boundary)
    details = boundary === -1 ? '' : details.slice(boundary + 2)
  }
  return { comparison, details, reason: message.failure_message || reason, trace: message.trace_id }
}
function messageReportIds(message: Message) {
  return message.report_ids?.length ? message.report_ids : (message.report_id ? [message.report_id] : [])
}
function isReportUpload(message: Message) {
  return message.mode === 'report_upload' || message.mode === 'report_auto_upload'
}
function analysisPending(message: Message) {
  return message.auto_analysis === 'recognizing' || message.auto_analysis === 'queued' || message.auto_analysis === 'processing'
}
function publicationYear(source: KnowledgeSource) {
  return source.published_year || source.published_on?.slice(0, 4) || source.version?.match(/\b(?:19|20)\d{2}\b/)?.[0]
}
function sourceCitationTitle(source: KnowledgeSource) {
  return [source.document || source.title, publicationYear(source), source.section,
    source.printed_page ? `第 ${source.printed_page} 页` : source.physical_page ? `PDF 第 ${source.physical_page} 页` : '']
    .filter(Boolean).join(' · ')
}
function citations(message: Message) {
  const sources: Record<string, { label: string; title: string; target: string }> = {}
  for (const [index, source] of (message.knowledge_sources || []).entries()) {
    sources[source.id] = { label: `文献 ${index + 1}`, title: sourceCitationTitle(source), target: citationTarget(message.id, source.id) }
  }
  for (const source of message.report_sources || []) {
    const label = source.date ? `报告 ${source.date}` : '报告'
    sources[source.id] = { label, title: label, target: citationTarget(message.id, source.id) }
  }
  return sources
}
function sourceReportIds(message: Message) {
  return [...new Set([...messageReportIds(message), ...(message.report_sources || []).map(source => source.report_id)])]
}
function reportCitationTarget(message: Message, reportId: number) {
  const source = message.report_sources?.find(source => source.report_id === reportId)
  return source ? citationTarget(message.id, source.id) : undefined
}
function citationTarget(messageId: number, id: string) {
  return `chat-evidence-${messageId}-${id}`
}
function answerModeLabel(message: Message) {
  if (message.evidence_origin === 'pasted_report') {
    return message.mode === 'model' ? 'AI 解读 · 粘贴的报告文字' : '本地整理 · 粘贴的报告文字'
  }
  if (message.mode === 'model') return messageReportIds(message).length ? 'AI 解读 · 基于报告数据' : 'AI 生成'
  if (message.mode === 'memory') return '本地健康记忆'
  if (message.mode === 'knowledge') return '本地知识库'
  return '依据已保存档案整理'
}
function showCitation(messageId: number, id: string) {
  const target = document.getElementById(citationTarget(messageId, id))
  const details = target?.closest('details')
  if (!target || !details) return
  details.open = true
  target.focus({ preventScroll: true })
  target.scrollIntoView({ block: 'nearest' })
}
const knowledgePagePreview = ref('')
function previewKnowledgePage(messageId: number, sourceId: string) {
  const target = citationTarget(messageId, sourceId)
  knowledgePagePreview.value = knowledgePagePreview.value === target ? '' : target
}
function knowledgePreviewUrl(source: KnowledgeSource) {
  if (!source.local_pdf_url) return
  const url = new URL(source.local_pdf_url, window.location.origin)
  url.hash = ''
  url.searchParams.set('preview', 'true')
  return url.pathname + url.search
}
const copyState = ref<{ messageId: number; status: 'copied' | 'failed' } | null>(null)
let copyStateTimer: ReturnType<typeof setTimeout> | undefined
const sourceReports = ref<Record<number, MedicalReport>>({})
const sourceErrors = ref<Record<number, string>>({})
const sourceLoading = ref<Record<number, boolean>>({})
async function loadReportSource(event: Event, reportId: number) {
  if (!(event.target as HTMLDetailsElement).open || sourceLoading.value[reportId]) return
  const member = props.memberId
  sourceLoading.value[reportId] = true
  sourceErrors.value[reportId] = ''
  try {
    const report = await props.request(`/members/${member}/reports/${reportId}`)
    if (member === props.memberId) sourceReports.value[reportId] = report
  } catch {
    if (member === props.memberId) sourceErrors.value[reportId] = '明细加载失败，请重新展开重试。'
  } finally {
    if (member === props.memberId) sourceLoading.value[reportId] = false
  }
}
watch(() => props.memberId, () => {
  sourceReports.value = {}
  sourceErrors.value = {}
  sourceLoading.value = {}
})
const chats = ref<Chat[]>([])
const activeChat = ref<number | null>(null)
const historyOpen = ref(false)
const historyPanel = ref<HTMLElement>()
const historyTrigger = ref<HTMLButtonElement>()
watch(historyOpen, async open => {
  await nextTick()
  if (open) historyPanel.value?.querySelector<HTMLButtonElement>('header button')?.focus()
  else historyTrigger.value?.focus({ preventScroll: true })
})
const historyLoading = ref(false)
const search = ref('')
const editingChat = ref<number | null>(null)
const editTitle = ref('')
const activeTitle = computed(() => chats.value.find(chat => chat.id === activeChat.value)?.title || '新对话')
const visibleChats = computed(() => chats.value.filter(chat => chat.title.toLowerCase().includes(search.value.trim().toLowerCase())))
const groupedChats = computed(() => {
  const today = dayFormat.format(new Date())
  const yesterday = dayFormat.format(new Date(Date.now() - 86400000))
  const groups: { label: string; chats: Chat[] }[] = []
  for (const chat of visibleChats.value) {
    const day = dayFormat.format(new Date(chat.updated_at))
    const label = day === today ? '今天' : day === yesterday ? '昨天' : day.slice(0, 7).replace('-', ' 年 ') + ' 月'
    let group = groups.find(group => group.label === label)
    if (!group) { group = { label, chats: [] }; groups.push(group) }
    group.chats.push(chat)
  }
  return groups
})
const input = ref('')
const sending = ref(false)
const sendingReport = ref(false)
const sendingWithAI = ref(false)
const draftReply = ref('')
const reportStage = ref<ReportStage>()
const revealingSavedReply = ref(false)
const interruptedSend = ref<{ userId: number; replyId: number; content: string; reportIds: number[]; useAI: boolean }>()
type ActiveReply = { controller: AbortController; reveal: ReturnType<typeof createReplyReveal>; stopRequested: boolean; timedOut: boolean; timeout?: number }
let activeReply: ActiveReply | undefined

function stopReply() {
  if (!activeReply) return
  if (revealingSavedReply.value) {
    activeReply.reveal.showAll()
    return
  }
  activeReply.stopRequested = true
  activeReply.controller.abort()
  activeReply.reveal.stop()
}
function discardActiveReply() {
  const reply = activeReply
  activeReply = undefined
  clearTimeout(reply?.timeout)
  reply?.controller.abort()
  reply?.reveal.stop()
  sending.value = false
  sendingReport.value = false
  sendingWithAI.value = false
  revealingSavedReply.value = false
  reportStage.value = undefined
  draftReply.value = ''
}
function retryInterruptedSend() {
  const attempt = interruptedSend.value
  if (!attempt) return
  if (attempt.useAI) {
    return requestReportAnalysis(attempt.content, attempt.reportIds, true)
  }
  return send(attempt.content, attempt.reportIds)
}
const retryReports = ref<number[]>([])
const reportPicker = ref(false)
const reportChoices = ref<number[]>([])
const reportTask = ref<{ messageId: number; question: string; count: number | null } | null>(null)
const pickingForReview = computed(() => !!reportTask.value && mentionsOcrError(reportTask.value.question))
const pickerReports = computed(() => [...props.reports].sort((a, b) => (b.report_date || '').localeCompare(a.report_date || '') || b.id - a.id))
const chosenReports = computed(() => reportChoices.value.map(id => props.reports.find(report => report.id === id)))
const selectionTarget = computed(() => reportTask.value?.count ? Math.min(reportTask.value.count, 6) : null)
const canAnalyzeSelection = computed(() => reportChoices.value.length > 0
  && (!selectionTarget.value || reportChoices.value.length === selectionTarget.value)
  && chosenReports.value.every(report => report?.ocr_status === 'done'))
const selectionWaiting = computed(() => chosenReports.value.some(report => !report || ['queued', 'processing', 'analyzing'].includes(report.ocr_status)))
const selectionFailed = computed(() => chosenReports.value.some(report => report?.ocr_status === 'failed'))
const unavailableChoices = computed(() => reportChoices.value.filter(id => !props.reports.some(report => report.id === id)))
const reportLabel = (report: MedicalReport) => `${report.report_date || '日期待确认'} · ${report.test_name ? reportTitle(report) : report.name}`
function mentionsOcrError(question: string) {
  return /(?:OCR|识别|读数|提取|项目名|数值|数字|单位|小数点|参考范围|参考区间|这一项|那一项|这行|那行).{0,14}(?:错[了的]|错误|出错|有错|有误|不对|不准|错位|串行|串列|对不上|弄反)/i.test(question)
}
function focusedReportIds() {
  for (const message of messages.value.slice(-12).reverse()) {
    if (message.upload_receipt) continue
    const ids = messageReportIds(message)
    if (ids.length) return ids
    if (message.role === 'assistant' && message.mode !== 'archive_hint' && !message.content.startsWith('我是小康，可以帮你查看家庭健康档案')) break
  }
  return []
}
function requestedCount(question: string) {
  const match = question.match(/(?<![第\d一二两三四五六七八九十])([1-9]\d*|[一二两三四五六七八九十])\s*[份个张]\s*(?:体检|检查|检验|化验)?\s*(?:报告|单|结果)/)
  if (match) return Number(match[1]) || ({ 一: 1, 二: 2, 两: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9, 十: 10 } as Record<string, number>)[match[1]!] || null
  return /对比|比较|这两|这俩/.test(question) ? 2 : null
}
function openReportPicker(message: Message) {
  if (reportTask.value?.messageId !== message.id) {
    const index = messages.value.findIndex(row => row.id === message.id)
    const question = messages.value.slice(0, index).reverse().find(row => row.role === 'user' && row.content.trim())?.content || '帮我解读体检报告'
    reportTask.value = { messageId: message.id, question, count: requestedCount(question) }
    reportChoices.value = []
  }
  reportPicker.value = true
  showTools.value = false
}
function retryReportAnalysis(message: Message) {
  const index = messages.value.findIndex(row => row.id === message.id)
  const ids = messageReportIds(message)
  if (index < 0 || !ids.length) return
  const previous = messages.value.slice(0, index).reverse().find(row => row.role === 'user')
  const question = previous?.role === 'user' && !previous.content.startsWith('上传报告「')
    ? previous.content : '请解读所选体检报告'
  void requestReportAnalysis(question, ids)
}
function closeReportPicker() {
  reportPicker.value = false
}
function resetReportTask() {
  closeReportPicker()
  reportTask.value = null
  reportChoices.value = []
  retryReports.value = []
}
function uploadForReportTask(message?: Message) {
  if (message) openReportPicker(message)
  uploadInput.value?.click()
}
async function submitReportChoice() {
  if (!canAnalyzeSelection.value || !reportTask.value || sending.value || uploading.value || historyLoading.value || props.loading || !props.canRead) return
  const task = reportTask.value
  const ids = [...reportChoices.value]
  closeReportPicker()
  const succeeded = pickingForReview.value || replyMode.value === 'local'
    ? await send(task.question, ids) : await requestReportAnalysis(task.question, ids)
  if (succeeded && reportTask.value === task) resetReportTask()
  else if (reportTask.value === task) reportPicker.value = true
}
const uploading = ref(false)
const uploadInput = ref<HTMLInputElement>()
const pendingFiles = ref<{ file: File; url: string }[]>([])
let pendingUpload: { token: string; text: string; history: boolean; healthContext: boolean } | undefined
const includeUploadHistory = ref(false)
const includeUploadHealthContext = ref(false)
const uploadedIds = ref<number[]>([])
const uploadSummary = ref('')
const error = ref('')
const modelStatus = ref('正在读取模型状态')
const initialModelStatusLoading = ref(true)
const consentDialog = ref<HTMLDialogElement>()
const modelDestination = ref('')
const modelLabel = ref('AI')
type ReplyMode = 'ai' | 'local'
function storedReplyMode(): ReplyMode {
  try { return sessionStorage.getItem('jiahe-chat-reply-mode') === 'local' ? 'local' : 'ai' }
  catch { return 'ai' }
}
const replyPreference = ref<ReplyMode>(storedReplyMode())
const replyMode = computed<ReplyMode>(() => modelDestination.value ? replyPreference.value : 'local')
function chooseReplyMode(mode: ReplyMode) {
  replyPreference.value = mode
  try { sessionStorage.setItem('jiahe-chat-reply-mode', mode) } catch { /* Mode still applies in this chat. */ }
}
const includeHistory = ref(false)
const includeHealthContext = ref(false)
type AnalysisChoice = { destination?: string; includeHistory?: boolean; includeHealthContext?: boolean }
const pendingAnalysis = ref<{ ids: number[]; destination: string; question: string } | null>(null)
let resolveAnalysis: ((choice: AnalysisChoice | null) => void) | undefined
const preparingAnalysis = ref(false)
function finishAnalysis(choice: AnalysisChoice | null) {
  const resolve = resolveAnalysis
  resolveAnalysis = undefined
  pendingAnalysis.value = null
  consentDialog.value?.close()
  resolve?.(choice)
}
async function requestReportAnalysis(question: string, ids: number[], requireModel = false) {
  if (!question.trim() || sending.value || uploading.value || memorySaving.value || historyLoading.value || props.loading
      || preparingAnalysis.value || resolveAnalysis || !props.canRead) return false
  const member = props.memberId
  const chat = activeChat.value
  preparingAnalysis.value = true
  await refreshModelStatus()
  preparingAnalysis.value = false
  if (member !== props.memberId || chat !== activeChat.value || !props.canRead || !consentDialog.value) return false
  if (requireModel && !modelDestination.value) {
    error.value = '当前无法确认 AI 服务，请重试或切换到本地档案。'
    return false
  }
  let choice: AnalysisChoice | null = {}
  if (modelDestination.value) {
    includeHistory.value = false
    includeHealthContext.value = false
    choice = await new Promise<AnalysisChoice | null>(resolve => {
      resolveAnalysis = resolve
      pendingAnalysis.value = { ids: [...ids], destination: modelDestination.value, question }
      void nextTick(() => {
        if (resolveAnalysis === resolve) consentDialog.value?.showModal()
      })
    })
  }
  if (!choice || member !== props.memberId || chat !== activeChat.value || !props.canRead) return false
  return await send(question, ids, choice)
}
function submitPrompt(question = input.value) {
  const text = question.trim()
  if (!text || initialModelStatusLoading.value || preparingAnalysis.value) return
  const selected = text === input.value.trim() ? retryReports.value : []
  if (looksLikePastedReport(text)) {
    return replyMode.value === 'local' ? send(text, []) : requestReportAnalysis(text, [], true)
  }
  if (replyMode.value === 'local') return send(text, selected)
  const shortAnalysis = /^(?:请|能不能|可以|麻烦)?(?:帮我|给我|帮忙)?(?:再|继续|接着)?(?:(?:分析|解读|解释|解一下|看一看|看看|看)(?:一下|下)?(?:这份|这张|这个|这次)?(?:吧|吗)?|(?:这份|这张|这个|这次|上面这份)(?:呢|报告呢)|有什么(?:问题|异常)|(?:严重|正常)吗)$/.test(text.replace(/[\s，。！？、；,.!?]+/g, ''))
  const reportReference = /(?:这|那)(?:份|张)(?:报告|单)|刚上传|(?:上一|前一|第[一二三四五六七八九十\d]+)项|这(?:项|次|个结果|些指标|和.{0,16}有(?:什么)?关系)|刚才的(?:数值|指标|结果)/.test(text)
  const linked = shortAnalysis || reportReference ? focusedReportIds() : []
  const ids = selected.length ? selected : linked
  const eligible = ids.every(id => props.reports.some(report => report.id === id && report.ocr_status === 'done'))
  if (mentionsOcrError(text)) return send(text, eligible ? ids : [])
  if (!eligible) return send(text, [])
  const reportQuestion = /报告|化验单|检查单|检验单|体检|化验结果/.test(text) && /分析|解读|看|异常|严重|解一下|意思|比较|对比/.test(text)
  const count = reportQuestion ? requestedCount(text) : null
  const memoryTask = /^(?:小康[，,、：:\s]*)?(?:请)?(?:帮我记住|记住|帮我记一下)/.test(text)
    || (!text.includes('用药计划') && /记住了什么|记得什么|健康记忆|对话记忆|我的过敏|我对什么过敏|我有哪些过敏|我的用药|我的家族病史/.test(text))
  if (memoryTask || (count && Math.min(count, 6) !== ids.length) || ((reportQuestion || shortAnalysis) && !ids.length)) {
    return send(text, [])
  }
  return requestReportAnalysis(text, ids, true)
}

function looksLikePastedReport(text: string) {
  return text.length >= 55 && /报告|检验单|检查单|化验单|体检结果/.test(text)
    && new Set(text.match(/参考(?:区间|范围|值)?|结果|项目|单位/g)).size >= 2
}

function composerKey(event: KeyboardEvent) {
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return
  event.preventDefault()
  void submitComposer()
}
const showTools = ref(false)
const conversation = ref<HTMLElement>()
let conversationObserver: ResizeObserver | undefined
let followingLatest = true
let lastScrollTop = 0
function trackScroll() {
  const el = conversation.value
  if (!el) return
  const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight <= 12
  if (el.scrollTop < lastScrollTop && !nearBottom) followingLatest = false
  else if (nearBottom) followingLatest = true
  lastScrollTop = el.scrollTop
}
function fallbackCopy(text: string) {
  const textarea = document.createElement('textarea')
  textarea.value = text
  textarea.setAttribute('readonly', '')
  textarea.style.position = 'fixed'
  textarea.style.opacity = '0'
  textarea.style.pointerEvents = 'none'
  document.body.append(textarea)
  textarea.select()
  const copied = document.execCommand('copy')
  textarea.remove()
  if (!copied) throw new Error('Clipboard copy failed')
}
async function copyAssistantMessage(message: Message) {
  if (message.role !== 'assistant' || !message.content.trim()) return
  const sources = citations(message)
  const text = message.content.replace(/\[((?:KB|REPORT)-\d+)\]/g, (_, id: string) =>
    sources[id] ? `〔${sources[id].title}〕` : '')
  try {
    if (navigator.clipboard?.writeText) {
      try { await navigator.clipboard.writeText(text) }
      catch { fallbackCopy(text) }
    } else fallbackCopy(text)
    copyState.value = { messageId: message.id, status: 'copied' }
  } catch {
    copyState.value = { messageId: message.id, status: 'failed' }
  }
  clearTimeout(copyStateTimer)
  copyStateTimer = setTimeout(() => { copyState.value = null }, 2200)
}
const previewDialog = ref<HTMLDialogElement>()
const imagePreview = ref<{ attachment: Attachment; time: string } | null>(null)
const memoryDrafts = ref<Record<number, string>>({})
const memoryCategories = ref<Record<number, string>>({})
const memorySaving = ref(false)
async function saveMemory(message: Message) {
  if (!props.canWrite || sending.value || memorySaving.value || !message.memory_proposal) return
  const current = version
  const content = (memoryDrafts.value[message.id] ?? message.memory_proposal.content).trim()
  if (!content) return
  memorySaving.value = true; error.value = ''
  try {
    await props.request(`/members/${props.memberId}/memories`, { method: 'POST', body: JSON.stringify({ content, category: memoryCategories.value[message.id] || 'other', source_message_id: message.id, confirmed: true }) })
    if (current === version) await loadHistory()
  } catch (e) { if (current === version) error.value = (e as Error).message }
  finally { memorySaving.value = false }
}
const clockFormat = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
const fullTimeFormat = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' })
const dayFormat = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' })
const displayMessages = computed(() => {
  let previousDay = ''
  const today = dayFormat.format(new Date())
  const yesterday = dayFormat.format(new Date(Date.now() - 86400000))
  return messages.value.map(message => {
    const date = message.created_at ? new Date(message.created_at) : null
    const failure = reportFailure(message)
    if (!date || Number.isNaN(date.getTime())) return { ...message, failure, dayLabel: '', clock: '', fullTime: '' }
    const day = dayFormat.format(date)
    const dayLabel = day !== previousDay ? (day === today ? '今天' : day === yesterday ? '昨天' : day.replaceAll('-', '/')) : ''
    previousDay = day
    return { ...message, failure, dayLabel, clock: clockFormat.format(date), fullTime: fullTimeFormat.format(date) }
  })
})
async function openImage(attachment: Attachment, time: string) {
  imagePreview.value = { attachment, time }
  await nextTick()
  previewDialog.value?.showModal()
}
let version = 0
let memberVersion = 0
function storageKey() { return `xiaokang-active-chat-${props.memberId}` }
function reportTaskStorageKey(chatId: number) { return `xiaokang-report-task-${props.memberId}-${chatId}` }
watch([reportTask, reportChoices, reportPicker], () => {
  if (!activeChat.value || !props.canRead) return
  try {
    const key = reportTaskStorageKey(activeChat.value)
    if (reportTask.value) sessionStorage.setItem(key, JSON.stringify({ task: reportTask.value, choices: reportChoices.value, open: reportPicker.value }))
    else sessionStorage.removeItem(key)
  } catch { /* The active task still works when browser storage is unavailable. */ }
}, { deep: true })
async function refreshChats() {
  const memberId = props.memberId
  const rows = await props.request(`/members/${memberId}/assistant/conversations`)
  if (memberId === props.memberId) chats.value = rows
}
async function initializeChats() {
  const current = ++memberVersion
  ++version
  discardActiveReply()
  interruptedSend.value = undefined
  activeChat.value = null
  messages.value = []
  memoryDrafts.value = {}; memoryCategories.value = {}
  chats.value = []
  input.value = ''
  clearPendingFiles()
  resetReportTask()
  uploadedIds.value = []
  uploadSummary.value = ''
  historyOpen.value = false
  error.value = ''
  if (!props.memberId || !props.canRead) return
  historyLoading.value = true
  try {
    await refreshChats()
    if (current !== memberVersion) return
    if (localStorage.getItem(storageKey()) === 'new') return
    const saved = Number(localStorage.getItem(storageKey()))
    const chat = chats.value.find(chat => chat.id === saved) || chats.value[0]
    if (chat) await selectChat(chat.id)
  } catch (e) { if (current === memberVersion) error.value = (e as Error).message }
  finally { if (current === memberVersion) historyLoading.value = false }
}
async function selectChat(id: number) {
  let savedTask: string | null = null
  try { savedTask = sessionStorage.getItem(reportTaskStorageKey(id)) } catch { /* Optional session state. */ }
  activeChat.value = id
  localStorage.setItem(storageKey(), String(id))
  historyOpen.value = false
  editingChat.value = null
  input.value = ''
  clearPendingFiles()
  resetReportTask()
  uploadedIds.value = []
  uploadSummary.value = ''
  showTools.value = false
  await loadHistory()
  if (savedTask && activeChat.value === id && props.canRead) {
    try {
      const saved = JSON.parse(savedTask)
      if (messages.value.some(message => message.id === saved.task?.messageId && message.mode === 'report_selection')) {
        reportTask.value = saved.task
        reportChoices.value = Array.isArray(saved.choices) ? saved.choices.filter((value: unknown) => typeof value === 'number').slice(0, 6) : []
        reportPicker.value = !!saved.open
      }
    } catch { /* An invalid saved draft can be selected again from the message. */ }
  }
}
async function newChat() {
  if (sending.value || uploading.value || historyLoading.value) return
  ++version
  activeChat.value = null
  localStorage.setItem(storageKey(), 'new')
  messages.value = []
  interruptedSend.value = undefined
  input.value = ''
  clearPendingFiles()
  resetReportTask()
  error.value = ''
  uploadedIds.value = []
  uploadSummary.value = ''
  historyOpen.value = false
  showTools.value = false
  conversation.value?.scrollTo({ top: 0 })
}
async function ensureChat(signal?: AbortSignal) {
  if (activeChat.value) return activeChat.value
  const memberId = props.memberId
  const row: Chat = await props.request(`/members/${memberId}/assistant/conversations`, { method: 'POST', body: JSON.stringify({}), signal })
  if (memberId !== props.memberId) throw new Error('成员已切换，请重新发送')
  chats.value.unshift(row)
  activeChat.value = row.id
  localStorage.setItem(storageKey(), String(row.id))
  return row.id
}
async function renameChat(chat: Chat) {
  const title = editTitle.value.trim()
  if (!title) return
  try {
    const row: Chat = await props.request(`/members/${props.memberId}/assistant/conversations/${chat.id}`, { method: 'PATCH', body: JSON.stringify({ title }) })
    chat.title = row.title
    editingChat.value = null
  } catch (e) { error.value = (e as Error).message }
}
const questions = ['帮我解读体检报告', '最近的健康指标怎么样？', '今天的计划完成了吗？']

function removePendingFile(index: number) {
  const [removed] = pendingFiles.value.splice(index, 1)
  if (removed) URL.revokeObjectURL(removed.url)
  pendingUpload = undefined
}
function clearPendingFiles() {
  for (const { url } of pendingFiles.value) URL.revokeObjectURL(url)
  pendingFiles.value = []
  pendingUpload = undefined
  includeUploadHistory.value = false
  includeUploadHealthContext.value = false
}
function chooseAttachments(event: Event) {
  const target = event.target as HTMLInputElement
  const files = Array.from(target.files || [])
  target.value = ''
  if (!files.length || !props.canWrite || sending.value || uploading.value) return
  const task = reportPicker.value ? reportTask.value : null
  const slots = Math.max(0, task ? (selectionTarget.value || 6) - reportChoices.value.length : 6)
  if (pendingFiles.value.length + files.length > slots) {
    error.value = `这次最多还能添加 ${Math.max(0, slots - pendingFiles.value.length)} 份报告。`
    return
  }
  if (files.some(file => file.size > 10 * 1024 * 1024)) {
    error.value = '每份报告须在 10 MB 以内，请重新选择。'
    return
  }
  pendingFiles.value.push(...files.map(file => ({ file, url: URL.createObjectURL(file) })))
  pendingUpload = undefined
  showTools.value = false
  error.value = ''
}

function submitComposer() {
  return pendingFiles.value.length ? sendAttachments() : submitPrompt()
}

async function sendAttachments() {
  if (sending.value || uploading.value || props.loading || historyLoading.value || !props.canWrite || !props.canRead) return
  const files = [...pendingFiles.value]
  const text = input.value.trim()
  const task = reportPicker.value ? reportTask.value : null
  if (task && reportChoices.value.length + files.length > (selectionTarget.value || 6)) {
    error.value = '待选报告已超过本次所需数量，请减少附件。'
    return
  }
  const member = props.memberId
  const current = version
  uploading.value = true
  uploadSummary.value = ''
  showTools.value = false
  error.value = ''
  const history = !task && includeUploadHistory.value
  const healthContext = !task && includeUploadHealthContext.value
  if (!pendingUpload || pendingUpload.text !== text || pendingUpload.history !== history || pendingUpload.healthContext !== healthContext) {
    const token = Array.from(crypto.getRandomValues(new Uint8Array(18)), byte => byte.toString(16).padStart(2, '0')).join('')
    pendingUpload = { token, text, history, healthContext }
  }
  const optimistic: Message = {
    id: -Date.now(), role: 'user', mode: task ? 'report_upload' : 'report_auto_upload', content: text, uploading: true, created_at: new Date().toISOString(),
    attachments: files.map(({ file, url }) => ({ report_id: 0, name: file.name, mime: file.type, url })),
  }
  messages.value.push(optimistic)
  await scrollToBottom()
  try {
    const chatId = await ensureChat()
    if (version !== current || member !== props.memberId) return
    const form = new FormData()
    for (const { file } of files) form.append('file', file)
    form.append('content', text)
    form.append('upload_token', pendingUpload.token)
    if (history) form.append('include_report_history', 'true')
    if (healthContext) form.append('include_health_context', 'true')
    form.append('ocr_destination', 'https://api.deepseek.com')
    const result: { reports: (MedicalReport & { duplicate: boolean })[] } = await props.request(
      `/members/${member}/reports?source=chat&batch=true&conversation_id=${chatId}&analysis=${task ? 'deferred' : 'auto'}`,
      { method: 'POST', body: form },
    )
    if (version !== current) return
    const identifiers = result.reports.map(report => report.id)
    uploadedIds.value = [...new Set([...uploadedIds.value, ...identifiers])]
    if (task && reportTask.value === task) reportChoices.value = [...new Set([...reportChoices.value, ...identifiers])]
    const saved = result.reports.filter(report => !report.duplicate).length
    const reused = result.reports.length - saved
    uploadSummary.value = [saved ? `${saved} 份新报告已归档` : '', reused ? `${reused} 份已存在，已关联原件` : ''].filter(Boolean).join('；')
    input.value = ''
    clearPendingFiles()
    await loadHistory()
    emit('uploaded')
    void refreshChats().catch(() => { /* The upload is already saved. */ })
  } catch (e) {
    if (version === current) {
      messages.value = messages.value.filter(message => message.id !== optimistic.id)
      error.value = (e as Error).message
    }
  } finally {
    uploading.value = false
  }
}

async function loadHistory() {
  const current = ++version
  messages.value = []
  interruptedSend.value = undefined
  error.value = ''
  if (!props.memberId || !props.canRead || !activeChat.value) return
  historyLoading.value = true
  try {
    const rows = await props.request(`/members/${props.memberId}/assistant/messages?conversation_id=${activeChat.value}`)
    if (version === current) {
      messages.value = rows
    }
  } catch (e) {
    if (version === current) error.value = (e as Error).message
  } finally {
    if (version === current) {
      // Render the messages before measuring: while loading, only the placeholder exists.
      historyLoading.value = false
      const latest = messages.value.at(-1)
      if (latest?.role === 'assistant' && reportFailure(latest)) await scrollToReply(latest.id)
      else if (messages.value.length) await scrollToBottom()
      else { await nextTick(); conversation.value?.scrollTo({ top: 0 }) }
    }
  }
}
async function scrollToBottom(force = true) {
  if (force) followingLatest = true
  await nextTick()
  const el = conversation.value
  if (followingLatest && el) {
    el.scrollTo({ top: el.scrollHeight })
    lastScrollTop = el.scrollTop
  }
}
async function scrollToReply(messageId: number) {
  await nextTick()
  const reply = conversation.value?.querySelector(`[data-message-id="${messageId}"]`)
  if (reply) {
    followingLatest = false
    reply.scrollIntoView({ block: 'start' })
  }
}
async function send(text: string, reportIds: number[], choice: AnalysisChoice = {}) {
  const content = text.trim()
  if (!content || sending.value || uploading.value || memorySaving.value || historyLoading.value || props.loading || !props.canRead) return
  if (reportTask.value && content !== reportTask.value.question) closeReportPicker()
  const current = version
  const member = props.memberId
  const reply: ActiveReply = {
    controller: new AbortController(), stopRequested: false, timedOut: false,
    reveal: createReplyReveal(text => {
      if (activeReply !== reply) return
      draftReply.value = text
      void scrollToBottom(false)
    }),
  }
  activeReply = reply
  const isCurrent = () => activeReply === reply && version === current && member === props.memberId && props.canRead
  function watchNetwork() {
    clearTimeout(reply.timeout)
    reply.timeout = window.setTimeout(() => {
      reply.timedOut = true
      reply.controller.abort()
    }, 35000)
  }
  sending.value = true
  sendingReport.value = reportIds.length > 0
  sendingWithAI.value = !!choice.destination
  retryReports.value = []
  error.value = ''
  input.value = ''
  const prior = interruptedSend.value
  if (prior?.content === content) messages.value = messages.value.filter(message => message.id !== prior.userId && message.id !== prior.replyId)
  interruptedSend.value = undefined
  const optimistic: Message = { id: -Date.now(), role: 'user', content, created_at: new Date().toISOString() }
  messages.value.push(optimistic)
  await scrollToBottom()
  try {
    if (!isCurrent()) return false
    watchNetwork()
    const chatId = await ensureChat(reply.controller.signal)
    if (!isCurrent()) return false
    const response = await props.requestResponse(`/members/${member}/assistant/messages`, {
      headers: { Accept: chatStreamType }, signal: reply.controller.signal,
      method: 'POST', body: JSON.stringify({ content, report_ids: reportIds, conversation_id: chatId,
        model_destination: choice.destination, include_report_history: choice.includeHistory, include_health_context: choice.includeHealthContext }),
    })
    const saved = await readChatReply<Message>(response, text => {
      if (isCurrent() && !reply.controller.signal.aborted) reply.reveal.append(text)
    }, watchNetwork, stage => {
      if (isCurrent()) {
        reportStage.value = stage
        void scrollToBottom(false)
      }
    })
    clearTimeout(reply.timeout)
    if (!isCurrent()) return false
    const answer = saved.find(message => message.role === 'assistant')
    if (answer?.content && !reportFailure(answer)) {
      revealingSavedReply.value = true
      const animation = reply.reveal.finish(answer.content)
      if (reply.stopRequested) reply.reveal.showAll()
      await animation
    }
    if (!isCurrent()) return false
    messages.value = messages.value.filter(m => m.id !== optimistic.id).concat(saved)
    draftReply.value = ''
    const selection = saved.find(message => message.mode === 'report_selection')
    if (selection) openReportPicker(selection)
    if (followingLatest && selection && answer) {
      await scrollToReply(answer.id)
    }
    void refreshChats().catch(() => { /* The reply is already saved. */ })
    return true
  } catch (e) {
    if (isCurrent()) {
      const incomplete = reply.stopRequested ? '已停止生成。' : reply.timedOut ? '连接超时，回答未完成。'
        : e instanceof TypeError ? '连接中断，回答未完成。' : (e as Error).message || '回答未完成。'
      const replyId = optimistic.id - 1
      messages.value.push({ id: replyId, role: 'assistant', content: draftReply.value, incomplete,
        mode: choice.destination && draftReply.value ? 'model' : undefined, created_at: new Date().toISOString() })
      interruptedSend.value = { userId: optimistic.id, replyId, content, reportIds: [...reportIds], useAI: !!choice.destination }
      input.value = content
      retryReports.value = [...reportIds]
    }
    return false
  } finally {
    if (activeReply === reply) {
      discardActiveReply()
      await scrollToBottom(false)
    }
  }
}
watch(() => [props.memberId, props.canRead], initializeChats)
watch(() => [props.memberId, props.canRead, activeChat.value], () => {
  if (resolveAnalysis) finishAnalysis(null)
})
watch(() => props.memberId, () => { uploadedIds.value = []; previewDialog.value?.close(); imagePreview.value = null })
watch(() => props.reports.map(report => report.id + ':' + report.ocr_status).join(','), async () => {
  // Keep failed/missing selections visible so the user can retry or replace them.
  const ids = messages.value.flatMap(message => message.attachments?.map(attachment => attachment.report_id) || [])
  if (messages.value.some(message => analysisPending(message) || message.auto_analysis === 'blocked')) void refreshAutomaticAnalysis(true)
  else if (!sending.value && !uploading.value && !interruptedSend.value && props.reports.some(report => ids.includes(report.id) && ['done', 'failed'].includes(report.ocr_status))) await loadHistory()
})

let analysisPoll: ReturnType<typeof setInterval> | undefined
let refreshingAnalysis = false
let analysisUpdates = 0
const updatingAnalysis = ref<number>()
async function refreshAutomaticAnalysis(includeBlocked = false) {
  if (refreshingAnalysis || updatingAnalysis.value || uploading.value || historyLoading.value || !activeChat.value || !props.canRead) return
  const jobs = new Set(messages.value.filter(message => analysisPending(message)
    || (includeBlocked && message.auto_analysis === 'blocked')).map(message => message.id))
  if (!jobs.size) return
  const current = version
  const updateVersion = analysisUpdates
  refreshingAnalysis = true
  try {
    const rows: Message[] = await props.request(`/members/${props.memberId}/assistant/messages?conversation_id=${activeChat.value}`)
    if (current !== version || updateVersion !== analysisUpdates) return
    const updates = new Map(rows.filter(row => jobs.has(row.id)).map(row => [row.id, row]))
    messages.value = messages.value.map(message => updates.get(message.id) || message)
    await scrollToBottom(false)
  } catch { /* Retry on the next poll. */ }
  finally { refreshingAnalysis = false }
}
async function changeAutomaticAnalysis(message: Message, action: 'stop' | 'retry') {
  if (updatingAnalysis.value) return
  const current = version
  analysisUpdates++
  updatingAnalysis.value = message.id
  try {
    const updated: Message = await props.request(`/members/${props.memberId}/assistant/automatic-analysis/${message.id}`, {
      method: 'POST', body: JSON.stringify({ action }),
    })
    if (version === current) messages.value = messages.value.map(row => row.id === updated.id ? updated : row)
  } catch (e) {
    if (version === current) error.value = (e as Error).message
  } finally { updatingAnalysis.value = undefined }
}
async function refreshModelStatus() {
  try {
    const status = await props.request('/assistant/status')
    modelDestination.value = status.configured ? (status.memory_destination || '') : ''
    modelLabel.value = /^deepseek/i.test(status.model || '') ? 'DeepSeek' : 'AI'
    modelStatus.value = modelDestination.value ? '' : 'AI 服务未配置，当前使用本地档案'
  } catch {
    modelDestination.value = ''
    modelStatus.value = '暂时无法读取模型连接状态'
  }
}
onMounted(async () => {
  analysisPoll = setInterval(refreshAutomaticAnalysis, 1000)
  conversationObserver = new ResizeObserver(() => {
    if (followingLatest) conversation.value?.scrollTo({ top: conversation.value.scrollHeight })
  })
  if (conversation.value) conversationObserver.observe(conversation.value)
  await refreshModelStatus()
  initialModelStatusLoading.value = false
  await initializeChats()
  if (props.requestedReport) {
    const identifier = props.requestedReport
    await newChat()
    emit('analyzed')
    await requestReportAnalysis('请解读这份报告的主要发现。', [identifier])
  }
})
onUnmounted(() => { ++version; clearInterval(analysisPoll); clearPendingFiles(); discardActiveReply(); finishAnalysis(null); conversationObserver?.disconnect(); clearTimeout(copyStateTimer) })
</script>

<template>
  <section class="xiaokang-screen" :inert="historyOpen">
    <header class="assistant-header">
      <button ref="historyTrigger" class="icon-btn" aria-label="打开对话列表" @click="historyOpen = true"><Menu :size="25" /></button>
      <h1 :title="activeTitle">小康<small class="active-chat-title">{{ activeTitle }}</small></h1>
      <button class="icon-btn" aria-label="新建对话" :disabled="sending || uploading || historyLoading" @click="newChat"><SquarePen :size="22" /></button>
      <button class="member-switch member-avatar-trigger" aria-label="切换当前成员" :disabled="sending || uploading || loading" @click="emit('members')"><MemberAvatar :member-id="memberId" :relation="memberRelation" /><span>{{ memberName || '选择成员' }}</span><ChevronDown :size="14" /></button>
    </header>
    <Teleport to="body"><div v-if="historyOpen" class="chat-history-backdrop" @click.self="historyOpen = false" @keydown.esc="historyOpen = false" tabindex="-1">
      <aside ref="historyPanel" class="chat-history-panel" role="dialog" aria-modal="true" aria-label="对话列表">
        <header><b>小康</b><button class="icon-btn" aria-label="关闭对话列表" autofocus @click="historyOpen = false"><X :size="22" /></button></header>
        <button class="history-new" :disabled="sending || uploading || historyLoading || !canRead" @click="newChat"><SquarePen :size="20" />新建对话</button>
        <label class="history-search"><Search :size="17" /><input v-model="search" aria-label="搜索对话" placeholder="搜索对话"></label>
        <p class="history-member">{{ memberName }}的对话</p>
        <div class="history-list">
          <p v-if="historyLoading" class="empty">正在加载…</p>
          <p v-else-if="!visibleChats.length" class="empty">{{ search ? '没有找到相关对话' : '开始第一段对话吧' }}</p>
          <section v-for="group in groupedChats" :key="group.label"><h2>{{ group.label }}</h2>
            <div v-for="chat in group.chats" :key="chat.id" class="history-row" :class="{ active: chat.id === activeChat }">
              <form v-if="editingChat === chat.id" @submit.prevent="renameChat(chat)"><input v-model="editTitle" aria-label="对话名称" maxlength="100" @keydown.esc.stop="editingChat = null"><button class="icon-btn" aria-label="保存对话名称"><Check :size="17" /></button><button class="icon-btn" type="button" aria-label="取消重命名" @click="editingChat = null"><X :size="17" /></button></form>
              <template v-else><button class="history-select" :disabled="sending || uploading" @click="selectChat(chat.id)"><MessageCircle :size="16" /><span>{{ chat.title }}</span></button><button class="icon-btn history-rename" :aria-label="'重命名 ' + chat.title" @click="editingChat = chat.id; editTitle = chat.title"><Pencil :size="15" /></button></template>
            </div>
          </section>
        </div>
        <footer><span>{{ memberName }}</span><small>每段对话独立保存</small></footer>
      </aside>
    </div></Teleport>
    <div ref="conversation" class="conversation" @scroll.passive="trackScroll">
      <p v-if="historyLoading" class="empty">正在加载对话…</p>
      <template v-else-if="!messages.length">
        <div class="assistant-intro">
          <span class="xiaokang-avatar"><HeartPulse :size="33" :stroke-width="1.8" /><i></i></span>
          <p class="hello">你好，我是小康</p>
          <h2>今天，想了解<br>什么健康近况？</h2>
          <p class="intro-description">一起看看{{ memberName || '家人' }}的健康近况吧。<br>记录、变化和日常计划，都可以问我。</p>
        </div>
        <div class="assistant-shortcuts">
          <button :disabled="uploading" @click="canWrite ? uploadInput?.click() : emit('navigate', '病历夹')"><span class="shortcut-icon peach"><FileHeart :size="23" /></span><b>上传报告</b><small>识别日期并归档</small></button>
          <button @click="emit('navigate', '慢病跟踪')"><span class="shortcut-icon violet"><Activity :size="23" /></span><b>健康趋势</b><small>关注每次变化</small></button>
          <button @click="emit('navigate', '生活计划')"><span class="shortcut-icon mint"><CalendarCheck :size="23" /></span><b>今日计划</b><small>打卡与执行情况</small></button>
        </div>
        <div class="suggested-questions"><p>你可以这样问小康</p><button v-for="question in questions" :key="question" :disabled="initialModelStatusLoading || preparingAnalysis || sending || loading || !canRead" @click="submitPrompt(question)">{{ question }}<Plus :size="16" /></button></div>
      </template>
      <div v-else class="chat-messages" aria-live="polite" @load.capture="scrollToBottom(false)">
        <p class="conversation-context">正在聊 · {{ memberName }}的健康档案</p>
        <template v-for="message in displayMessages" :key="message.id">
        <div v-if="message.dayLabel" class="chat-date-divider"><span>{{ message.dayLabel }}</span></div>
        <article class="chat-message" :class="message.role" :data-message-id="message.id">
          <div v-if="message.role === 'assistant'" class="message-author"><span class="mini-avatar"><HeartPulse :size="17" /></span>小康</div>
          <div v-if="message.attachments?.length" class="chat-attachments">
            <template v-for="attachment in message.attachments" :key="attachment.url">
              <button v-if="attachment.mime.startsWith('image/')" class="chat-photo" :aria-label="'查看上传图片 ' + attachment.name" @click="openImage(attachment, message.fullTime)"><img :src="attachment.url" :alt="attachment.name" loading="lazy"><span v-if="message.uploading" class="photo-uploading">正在上传…</span></button>
              <a v-else class="chat-document" :href="attachment.url" target="_blank" rel="noopener"><FileText :size="28" /><span><b>{{ attachment.name }}</b><small>{{ message.uploading ? '正在上传…' : 'PDF · 查看原件' }}</small></span></a>
            </template>
          </div>
          <div v-if="message.failure" class="chat-bubble chat-report-failure">
            <MarkdownMessage v-if="message.failure.comparison" :content="message.failure.comparison" :citations="citations(message)" @citation="showCitation(message.id, $event)" />
            <strong>报告解读未完成</strong>
            <p v-if="message.failure.reason">{{ message.failure.reason }}</p>
            <small v-if="message.failure.trace">查询编号 {{ message.failure.trace }}</small>
            <div v-if="messageReportIds(message).length" class="report-failure-action">
              <p>已保留所选报告，可直接重试。</p>
              <button type="button" class="secondary" :disabled="sending || uploading || loading || !canRead" @click="retryReportAnalysis(message)">重试解读</button>
            </div>
            <details v-if="message.failure.details">
              <summary>查看本地报告整理</summary>
              <MarkdownMessage :content="message.failure.details" :citations="citations(message)" @citation="showCitation(message.id, $event)" />
            </details>
          </div>
          <div v-else-if="message.incomplete || message.auto_analysis ? !!message.content : !message.attachments?.length || (message.content && (isReportUpload(message) || !message.content.startsWith('上传报告「')))" class="chat-bubble"><MarkdownMessage v-if="message.role === 'assistant'" :content="message.content" :citations="citations(message)" @citation="showCitation(message.id, $event)" /><template v-else>{{ message.content }}</template></div>
          <div v-if="message.auto_analysis" class="chat-interrupted" role="status">
            <span>{{ message.auto_analysis_note }}</span>
            <button v-if="analysisPending(message)" type="button" class="secondary" :disabled="!!updatingAnalysis" @click="changeAutomaticAnalysis(message, 'stop')">停止解读</button>
            <button v-else-if="message.auto_analysis === 'stopped' || message.auto_analysis === 'failed'" type="button" class="secondary" :disabled="!!updatingAnalysis" @click="changeAutomaticAnalysis(message, 'retry')">重试解读</button>
          </div>
          <button v-if="message.mode === 'report_upload' && message.content && message.attachments?.length && message.attachments.length === message.report_ids?.length && message.attachments.every(attachment => reports.some(report => report.id === attachment.report_id && report.ocr_status === 'done'))"
            type="button" class="secondary chat-upload-question" :disabled="sending || uploading || loading || !canRead" @click="requestReportAnalysis(message.content, messageReportIds(message))">让小康回答</button>
          <div v-if="message.incomplete" class="chat-interrupted">
            <span>{{ message.incomplete }}</span>
            <button v-if="interruptedSend?.replyId === message.id" class="secondary" type="button"
              :disabled="sending || uploading || loading || !canRead" @click="retryInterruptedSend">重试</button>
          </div>
          <details v-if="message.knowledge_sources?.length || message.knowledge_notice" class="chat-report-source">
            <summary>{{ message.knowledge_sources?.length ? '医学文献' : '证据说明' }}</summary>
            <ol v-if="message.knowledge_sources?.length" class="source-indicators knowledge-references">
              <li v-for="(source, index) in message.knowledge_sources" :id="citationTarget(message.id, source.id)" :key="source.id" tabindex="-1">
                <div class="knowledge-reference-title">
                  <span>文献 {{ index + 1 }}</span>
                  <a :href="source.source_url || source.url" target="_blank" rel="noopener noreferrer">{{ source.document || source.title }}</a>
                </div>
                <small>{{ [publicationYear(source), source.publisher].filter(Boolean).join(' · ') }}</small>
                <small>{{ source.chapter_path || source.section }}</small>
                <small v-if="source.printed_page || source.physical_page || source.page">
                  {{ [source.printed_page && `印刷第 ${source.printed_page} 页`, source.physical_page && `PDF 第 ${source.physical_page} 页`, !source.physical_page && !source.printed_page && source.page && `第 ${source.page} 页`].filter(Boolean).join(' · ') }}
                </small>
                <small v-if="source.excerpt || source.summary" class="knowledge-quote-label">{{ source.excerpt_kind === 'summary' ? '知识摘要' : source.excerpt_kind === 'original' ? '原文片段' : '引用片段' }}</small>
                <blockquote v-if="source.excerpt || source.summary" class="source-quote">{{ source.excerpt || source.summary }}</blockquote>
                <template v-if="source.local_pdf_url">
                  <a class="source-pdf-link" :href="source.local_pdf_url" target="_blank" rel="noopener">打开 PDF 对应页</a>
                  <button type="button" class="text-link source-pdf-link" :aria-expanded="knowledgePagePreview === citationTarget(message.id, source.id)" @click="previewKnowledgePage(message.id, source.id)">{{ knowledgePagePreview === citationTarget(message.id, source.id) ? '收起页图' : '预览原文页图' }}</button>
                  <img v-if="knowledgePagePreview === citationTarget(message.id, source.id)" class="source-pdf-preview" :src="knowledgePreviewUrl(source)" :alt="'PDF 物理页 ' + source.physical_page">
                </template>
              </li>
            </ol>
            <small v-if="message.knowledge_notice" class="knowledge-mode-note">{{ message.knowledge_notice }}</small>
          </details>
          <div v-if="message.mode === 'report_selection' && !(reportPicker && reportTask?.messageId === message.id)" class="report-task-actions">
            <button class="secondary" :disabled="sending || uploading || loading || !canRead" @click="openReportPicker(message)">选择已有报告</button>
            <button v-if="canWrite" class="secondary" :disabled="sending || uploading || loading || !canRead" @click="uploadForReportTask(message)">上传报告</button>
          </div>
          <button v-if="message.role === 'assistant' && message.mode === 'archive' && !message.failure && messageReportIds(message).some(id => reports.some(report => report.id === id && report.ocr_status === 'done'))"
            type="button" class="secondary" :disabled="sending || uploading || loading || !canRead" @click="retryReportAnalysis(message)">{{ modelDestination ? '让小康解读' : '整理报告' }}</button>
          <button v-if="message.role === 'assistant' && message.mode === 'archive' && messageReportIds(message).length === 1 && reports.some(report => report.id === messageReportIds(message)[0])"
            class="text-link" type="button" :disabled="sending || uploading || loading" @click="emit('openReport', messageReportIds(message)[0]!)">打开报告</button>
          <form v-if="reportPicker && reportTask?.messageId === message.id" class="chat-report-picker" :aria-label="pickingForReview ? '选择待核对报告' : '选择分析报告'" @submit.prevent="submitReportChoice">
            <header><strong>{{ pickingForReview ? '选择待核对的报告' : `选择要分析的${selectionTarget ? ` ${selectionTarget} 份` : ''}报告` }}</strong><button type="button" class="icon-btn" aria-label="收起报告选择" @click="closeReportPicker"><X :size="18" /></button></header>
            <p class="report-picker-member">当前健康档案：<b>{{ memberName }}</b><button type="button" class="text-link" :disabled="sending || uploading" @click="emit('members')">切换成员</button></p>
            <p v-if="!pickingForReview" class="report-picker-hint">同次检查一起解读，不同日期比较变化。</p>
            <p v-if="reportTask.count && reportTask.count > 6" class="report-picker-hint">每次最多分析 6 份，请分批选择。</p>
            <fieldset v-if="pickerReports.length || unavailableChoices.length" class="report-choice-list"><legend class="sr-only">{{ memberName }}的报告</legend>
              <label v-for="id in unavailableChoices" :key="`missing-${id}`" class="report-choice selected"><input v-model="reportChoices" type="checkbox" :value="id"><span><b>报告 #{{ id }} 暂不可用</b><small>可取消选择后重新添加报告</small></span></label>
              <label v-for="report in pickerReports" :key="report.id" class="report-choice" :class="{ selected: reportChoices.includes(report.id) }">
                <input v-model="reportChoices" type="checkbox" :value="report.id" :disabled="sending || uploading || (!reportChoices.includes(report.id) && (report.ocr_status !== 'done' || reportChoices.length >= (selectionTarget || 6)))">
                <span><b>{{ report.test_name ? reportTitle(report) : report.name }}</b><small>{{ report.report_date || '日期待确认' }} · {{ memberName }}<span v-if="report.ocr_status !== 'done'"> · {{ report.ocr_status === 'failed' ? '识别失败' : '正在识别' }}</span></small></span>
              </label>
            </fieldset>
            <p v-else class="report-picker-hint">{{ memberName }}的档案还没有报告{{ canWrite ? '，可以直接上传。' : '，请联系有维护权限的家人上传。' }}</p>
            <p class="report-selection-count" role="status">已选 {{ reportChoices.length }}{{ selectionTarget ? ` / ${selectionTarget}` : '' }} 份<span v-if="selectionWaiting"> · 正在识别</span><span v-else-if="selectionFailed"> · 识别失败，请取消该份或前往病历夹重试</span><span v-else-if="selectionTarget && reportChoices.length < selectionTarget"> · 请再选择 {{ selectionTarget - reportChoices.length }} 份</span></p>
            <div class="actions">
              <button v-if="canWrite" type="button" class="secondary" :disabled="uploading || sending || reportChoices.length >= (selectionTarget || 6)" @click="uploadForReportTask()"><Plus :size="16" />上传报告</button>
              <button v-if="selectionFailed" type="button" class="secondary" @click="emit('navigate', '病历夹')">查看识别进度</button>
              <button type="submit" class="primary" :disabled="!canAnalyzeSelection || sending || uploading || loading || !canRead">{{ selectionWaiting ? '等待识别完成' : pickingForReview ? '核对所选报告' : (selectionTarget || reportChoices.length ? `分析这 ${selectionTarget || reportChoices.length} 份报告` : '分析所选报告') }}</button>
            </div>
          </form>
          <div v-if="message.role === 'user' && !isReportUpload(message) && (message.report_ids?.length || 0) > 1" class="message-selected-reports"><span v-for="report in reports.filter(report => message.report_ids?.includes(report.id))" :key="report.id"><FileText :size="14" />{{ reportLabel(report) }}</span></div>
          <div v-if="message.role === 'assistant' && (message.auto_analysis === 'blocked' || ['report_review', 'report_pending'].includes(message.mode || '')) && messageReportIds(message).length" class="report-task-actions">
            <button v-for="report in reports.filter(report => messageReportIds(message).includes(report.id))" :key="report.id" type="button" class="secondary" @click="emit('openReport', report.id)">
              <FileText :size="15" />{{ message.mode === 'report_pending' && report.ocr_status !== 'done' && report.ocr_status !== 'failed' ? '查看识别进度' : message.mode !== 'report_review' ? '打开报告' : canWrite ? '核对报告' : '查看报告原件' }}{{ messageReportIds(message).length > 1 ? ` · ${reportLabel(report)}` : '' }}
            </button>
          </div>
          <template v-else-if="!message.auto_analysis" v-for="sourceReportId in sourceReportIds(message)" :key="sourceReportId">
          <details v-if="message.role === 'assistant' && reports.some(report => report.id === sourceReportId)" :id="reportCitationTarget(message, sourceReportId)" class="chat-report-source" tabindex="-1" @toggle="loadReportSource($event, sourceReportId)">
            <summary>个人健康数据 · {{ reportLabel(reports.find(report => report.id === sourceReportId)!) }}</summary>
            <p v-if="sourceLoading[sourceReportId]" class="source-note">正在加载报告明细…</p>
            <p v-if="sourceErrors[sourceReportId]" class="source-note" role="status">{{ sourceErrors[sourceReportId] }}</p>
            <template v-for="report in reports.filter(report => report.id === sourceReportId).map(report => sourceReports[report.id] || report)" :key="report.id">
              <a :href="`/api/v1/members/${memberId}/reports/${report.id}/file`" target="_blank" rel="noopener noreferrer">查看报告原件</a>
              <p v-if="report.indicators?.length" class="source-note">以下指标来自报告识别。</p>
              <ul v-if="report.indicators?.length" class="source-indicators">
                <li v-for="(item, index) in report.indicators" :key="index">
                  <strong>{{ item.name }}</strong>
                  <span>{{ item.value }} {{ item.unit }} · {{ item.flag }}</span>
                  <small>报告参考范围 {{ item.reference || '未识别' }}</small>
                </li>
              </ul>
              <p v-else class="source-note">指标明细请查看报告原件。</p>
            </template>
          </details>
          </template>
          <div v-if="message.memory_proposal" class="chat-memory-proposal"><h3>保存到{{ memberName }}的健康记忆</h3><template v-if="message.memory_proposal.saved"><p>{{ message.memory_proposal.state === 'deleted' ? '这条记忆已移入回收站，可在健康记忆页面恢复。' : '已保存。可前往健康记忆查看最新内容与生效状态。' }}</p><button class="text-link" @click="emit('navigate', '健康记忆')">管理健康记忆</button></template><template v-else-if="!message.memory_proposal.too_long && canWrite"><label>核对内容<textarea :value="memoryDrafts[message.id] ?? message.memory_proposal.content" maxlength="500" rows="3" @input="memoryDrafts[message.id] = ($event.target as HTMLTextAreaElement).value"></textarea></label><label>分类<select :value="memoryCategories[message.id] || 'other'" @change="memoryCategories[message.id] = ($event.target as HTMLSelectElement).value"><option value="other">其他健康信息</option><option value="allergy">过敏与不耐受</option><option value="medication">用药情况</option><option value="history">既往情况</option><option value="family_history">家族病史</option><option value="preference">生活偏好</option></select></label><small>请核对成员与内容。确认后保存到当前成员档案，获查看授权的账号可见；默认仅在本地使用。</small><button class="secondary" :disabled="memorySaving || !(memoryDrafts[message.id] ?? message.memory_proposal.content).trim()" @click="saveMemory(message)"><Check :size="15" />{{ memorySaving ? '保存中…' : '确认保存这条记忆' }}</button></template><p v-else>{{ message.memory_proposal.too_long ? '信息过长，请缩短后重新发送。' : '需要健康记录维护权限才能保存。' }}</p></div>
          <div class="chat-message-meta"><small v-if="message.mode && !isReportUpload(message) && !message.auto_analysis && !['report_selection', 'report_pending'].includes(message.mode)" class="answer-mode">{{ answerModeLabel(message) }}</small><time v-if="message.clock" :datetime="message.created_at || undefined" :title="message.fullTime">{{ message.clock }}</time><button v-if="message.role === 'assistant' && message.content.trim()" type="button" class="message-copy-button" :aria-label="copyState?.messageId === message.id && copyState.status === 'copied' ? '已复制小康回复' : '复制小康回复'" :title="copyState?.messageId === message.id && copyState.status === 'copied' ? '已复制' : '复制'" @click="copyAssistantMessage(message)"><Check v-if="copyState?.messageId === message.id && copyState.status === 'copied'" :size="14" /><Copy v-else :size="14" />{{ copyState?.messageId === message.id ? (copyState.status === 'copied' ? '已复制' : '复制失败') : '复制' }}</button></div>
        </article>
        </template>
        <article v-if="sending && draftReply" class="chat-message assistant" aria-live="off">
          <div class="message-author"><span class="mini-avatar"><HeartPulse :size="17" /></span>小康</div>
          <div class="chat-bubble chat-live-reply"><MarkdownMessage :content="draftReply" /></div>
          <small v-if="reportStage && !revealingSavedReply" class="chat-stream-progress" role="status">
            {{ reportStage === 'checking_report' ? '正在核对后续段落' : '正在生成后续解读' }}
          </small>
        </article>
        <div v-else-if="sending" class="thinking" role="status"><span></span><span></span><span></span>{{ reportStage === 'checking_report' ? '小康正在核对报告依据' : sendingReport ? '小康正在解读报告' : sendingWithAI ? '小康正在思考' : '小康正在整理记录' }}</div>
      </div>
      <p v-if="!canRead && !loading" class="chat-access-note">当前账号可查看获授权的生活计划。开启档案问答需要成员资料查看权限。</p>
    </div>
    <div class="composer-area">
      <input ref="uploadInput" type="file" accept=".jpg,.jpeg,.png,.pdf" multiple hidden aria-label="小康报告文件上传" @change="chooseAttachments">
      <p v-if="uploading" class="folder-progress" role="status">正在上传报告，请稍候…</p>
      <button v-if="uploadedIds.length" class="chat-folder-receipt" @click="emit('navigate', '病历夹')"><FileHeart :size="18" /><span>{{ uploadSummary || (uploadedIds.length + ' 份报告已放入病历夹') }}<small>{{ reports.some(r => uploadedIds.includes(r.id) && ['queued', 'processing'].includes(r.ocr_status)) ? 'DeepSeek 正在识别，可点击查看进度' : '查看报告与识别结果' }}</small></span><ChevronDown :size="15" /></button>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div v-if="showTools" class="composer-tools"><button v-if="canWrite" :disabled="uploading" @click="uploadInput?.click()"><FileHeart :size="19" />上传报告</button><button @click="emit('navigate', '病历夹'); showTools = false"><FileHeart :size="19" />病历夹</button><button v-if="canWrite" @click="emit('record'); showTools = false"><Activity :size="19" />记指标</button><button @click="emit('navigate', '健康记忆'); showTools = false"><MessageCircle :size="19" />健康记忆</button><button class="icon-btn" aria-label="收起工具" @click="showTools = false"><X :size="17" /></button></div>
      <ul v-if="pendingFiles.length" class="chat-upload-drafts" aria-label="待发送附件">
        <li v-for="({ file, url }, index) in pendingFiles" :key="url">
          <img v-if="file.type.startsWith('image/')" :src="url" alt=""><FileText v-else :size="22" />
          <span :title="file.name">{{ file.name }}</span>
          <button type="button" :aria-label="'移除 ' + file.name" :disabled="uploading" @click="removePendingFile(index)"><X :size="16" /></button>
        </li>
      </ul>
      <form class="chat-composer" @submit.prevent="submitComposer">
        <button v-if="canWrite" type="button" class="chat-attach-button" aria-label="添加照片或报告" :disabled="sending || uploading || loading || !canRead" @click="uploadInput?.click()"><ImagePlus :size="21" /></button>
        <MessageCircle v-else :size="22" class="composer-symbol" />
        <textarea v-model="input" rows="1" aria-label="向小康提问" :placeholder="pendingFiles.length ? '想让小康看什么？' : '问问小康，关心的事…'" :maxlength="pendingFiles.length ? 2000 : 16000" :disabled="sending || uploading || loading || !canRead" autocomplete="off" @keydown="composerKey"></textarea>
        <button v-if="sending" class="stop-reply" type="button" @click="stopReply">
          <Square v-if="!revealingSavedReply" :size="14" aria-hidden="true" />{{ revealingSavedReply ? '显示全文' : '停止生成' }}
        </button>
        <button v-else-if="input.trim() || pendingFiles.length" class="send-message" type="submit" aria-label="发送消息" :aria-describedby="pendingFiles.length ? 'chat-attachment-upload-note' : undefined" :disabled="uploading || initialModelStatusLoading || preparingAnalysis || loading || memorySaving || historyLoading || !canRead"><ArrowUp :size="22" /></button>
        <button v-else class="composer-plus" type="button" aria-label="打开快捷操作" @click="showTools = !showTools"><Plus :size="25" /></button>
      </form>
      <div v-if="pendingFiles.length" class="chat-upload-options">
        <p id="chat-attachment-upload-note" class="assistant-mode">{{ reportPicker ? '发送后，报告原图将上传至云端识别。' : '报告和问题将由云端识别、解读。' }}</p>
        <label v-if="!reportPicker" class="assistant-mode"><input v-model="includeUploadHistory" type="checkbox" :disabled="uploading"> 同时发送相关历史指标</label>
        <label v-if="!reportPicker" class="assistant-mode"><input v-model="includeUploadHealthContext" type="checkbox" :disabled="uploading"> 同时发送相关目标、计划和已授权的健康记忆</label>
      </div>
      <div v-else-if="modelDestination" class="chat-send-mode">
        <div class="chat-mode-picker" role="group" aria-label="小康回复方式">
          <button type="button" :aria-pressed="replyMode === 'ai'" :disabled="sending || preparingAnalysis" @click="chooseReplyMode('ai')">{{ modelLabel }}</button>
          <button type="button" :aria-pressed="replyMode === 'local'" :disabled="sending || preparingAnalysis" @click="chooseReplyMode('local')">本地档案</button>
        </div>
        <small>{{ replyMode === 'ai' ? '发送前确认' : '查看已保存档案' }}</small>
      </div>
      <p v-else class="assistant-mode">{{ modelStatus }}</p>
    </div>
    <dialog ref="consentDialog" class="modal" aria-label="确认发送给 AI" @cancel.prevent="finishAnalysis(null)">
      <template v-if="pendingAnalysis">
        <h2>确认发送给 AI</h2>
        <p>成员：{{ memberName }}</p>
        <p style="overflow-wrap:anywhere">接收服务：{{ pendingAnalysis.destination }}</p>
        <p v-if="!looksLikePastedReport(pendingAnalysis.question)" class="chat-consent-question">{{ pendingAnalysis.question }}</p>
        <template v-if="pendingAnalysis.ids.length || looksLikePastedReport(pendingAnalysis.question)">
          <p>发送本次问题和报告的结构化结果。</p>
          <ul v-if="pendingAnalysis.ids.length"><li v-for="id in pendingAnalysis.ids" :key="id">{{ reports.find(report => report.id === id)?.name || ('报告 #' + id) }}</li></ul>
          <label><input v-model="includeHistory" type="checkbox"> 同时发送该成员的相关历史指标</label>
          <label><input v-model="includeHealthContext" type="checkbox"> 同时发送与问题相关的目标、计划及已授权的健康记忆</label>
        </template>
        <p v-else>发送本次问题及相关的健康资料。追问时可能附带最近的相关问题。科普问题只使用公开医学资料。</p>
        <div class="actions">
          <button type="button" class="secondary" autofocus @click="finishAnalysis(null)">取消</button>
          <button type="button" class="secondary" @click="finishAnalysis({})">仅在本地整理</button>
          <button type="button" class="primary" @click="finishAnalysis({ destination: pendingAnalysis.destination, includeHistory, includeHealthContext })">确认发送</button>
        </div>
      </template>
    </dialog>
    <dialog ref="previewDialog" class="chat-image-dialog" aria-label="上传图片原图预览" @close="imagePreview = null" @click="($event.target === previewDialog) && previewDialog?.close()">
      <template v-if="imagePreview">
        <button class="image-preview-close" aria-label="关闭图片预览" autofocus @click="previewDialog?.close()"><X :size="24" /></button>
        <img :src="imagePreview.attachment.url" :alt="imagePreview.attachment.name">
        <footer><span>{{ imagePreview.attachment.name }}</span><time v-if="imagePreview.time">{{ imagePreview.time }}</time><a :href="imagePreview.attachment.url" target="_blank" rel="noopener">打开原图 ↗</a></footer>
      </template>
    </dialog>
  </section>
</template>
