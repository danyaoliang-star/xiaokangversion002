<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { isAndroidHost } from './apple-health'
const androidHost = isAndroidHost()
const openServerSettings = window.JiaheAndroid?.openServerSettings
import type { EChartsType } from 'echarts/core'
import { HeartPulse, LayoutDashboard, Users, FolderHeart, Activity, CalendarCheck, Plus, ArrowUpRight, ChevronDown, ChevronRight, LogOut, FileText, X, Check, Upload, ShieldCheck } from 'lucide-vue-next'
import { MessageCircle, UserRound, Menu, ArrowLeft, Settings, History, SlidersHorizontal } from 'lucide-vue-next'
import XiaokangChat from './components/XiaokangChat.vue'
import RagDebug from './components/RagDebug.vue'
import LoginPage from './components/LoginPage.vue'
import RecordReports from './components/RecordReports.vue'
import MedicalFolder, { type MedicalReport } from './components/MedicalFolder.vue'
import MyAccount from './components/MyAccount.vue'
import MemberSwitcher from './components/MemberSwitcher.vue'
import MemberAvatar from './components/MemberAvatar.vue'
import FamilyComparison from './components/FamilyComparison.vue'
import HealthMemories from './components/HealthMemories.vue'
import ChronicCare from './components/ChronicCare.vue'
import PlanCenter from './components/PlanCenter.vue'
import HealthHub from './components/HealthHub.vue'
import HealthOverview from './components/HealthOverview.vue'
import HealthMetricCard from './components/HealthMetricCard.vue'
import HealthTimeline from './components/HealthTimeline.vue'
import MarkdownMessage from './components/MarkdownMessage.vue'
import { reportTitle } from './report-labels'
import { clinicalDay, comparable, defaultMetrics, knownCondition, metricName, observationTime, plannedOn, type Care, type Catalog, type Observation, type Plan, type SavedAnalysis } from './health-overview'

type Member = { id: number; name: string; relation: string; birthday: string; note: string; scopes: string[] }
type Report = MedicalReport
const user = ref<{ name: string; username: string } | null>(null)
const checkingSession = ref(true)
const signingIn = ref(false)
const loginError = ref<{ message: string; field?: 'credentials' | 'captcha' }>()
const members = ref<Member[]>([])
const memberId = ref(0)
const member = computed(() => members.value.find(m => m.id === memberId.value))
const observations = ref<Observation[]>([])
const plans = ref<Plan[]>([])
const planRefreshKey = ref(0)
const reports = ref<Report[]>([])
const folderUploadInput = ref<HTMLInputElement>()
const medicalFolder = ref<InstanceType<typeof MedicalFolder>>()
const uploadProgress = ref('')
const requestedReport = ref<number | null>(null)
const openedReport = ref<number | null>(null)
function analyzeReport(identifier: number) {
  requestedReport.value = identifier
  navigate('小康')
}
let reportPoll: ReturnType<typeof setInterval> | undefined
let permissionPoll: ReturnType<typeof setInterval> | undefined
let checkingPermissions = false
const grants = ref<{ id: number; username: string; scope: string }[]>([])
const catalog = ref<Catalog>({})
const page = ref('小康')
const healthLanding = computed(() => ['健康总览', '健康设备'].includes(page.value))
const healthSecondary = computed(() => ['全部指标', '指标详情', '健康洞察', '健康时间轴', '复查提醒'].includes(page.value))
const mainElement = ref<HTMLElement>()
const drawer = ref(false)
const memberPicker = ref(false)
type MainTab = '小康' | '健康' | '计划' | '我的'
type ParentPage = { page: string; tab: MainTab; scrollTop: number }
const parentPages = ref<ParentPage[]>([])
const parentPage = computed(() => parentPages.value.at(-1))
const pageTab = computed<MainTab>(() => {
  if (page.value === '小康') return '小康'
  if (page.value === '生活计划') return '计划'
  return ['我的', '家庭成员', '健康档案', '设置', '家庭对照', '健康记忆', 'RAG 检索调试'].includes(page.value) ? '我的' : '健康'
})
const bottomTab = computed(() => parentPage.value?.tab ?? pageTab.value)
const backTarget = computed(() => {
  if (parentPage.value) return parentPage.value.page
  if (page.value === '指标详情') return '全部指标'
  if (page.value === '健康记忆') return '健康档案'
  if (page.value === 'RAG 检索调试') return '设置'
  if (['健康档案', '设置', '家庭成员', '家庭对照'].includes(page.value)) return '我的'
  if (healthSecondary.value || ['病历夹', '健康记录', '慢病跟踪'].includes(page.value)) return '健康总览'
  return undefined
})
const showMemberSwitcher = computed(() => !['小康', '我的', '设置', '家庭成员', '家庭对照', '生活计划'].includes(page.value))
function addMember() {
  drawer.value = false
  memberPicker.value = false
  memberForm.value = { name: '', relation: '家人', birthday: '', note: '' }
  modal.value = '添加家庭成员'
}
async function selectMember(id: number) {
  if (busy.value || loading.value) return
  if (id !== memberId.value && medicalFolder.value?.confirmLeavingReview(() => { void selectMember(id) })) return
  memberPicker.value = false
  drawer.value = false
  if (id === memberId.value) return
  memberId.value = id
  notice.value = ''
  error.value = ''
  await loadMember()
}
function openLinkedPage(target: string) {
  if (target === '生活计划' || target === '健康总览') navigate(target)
  else openSubpage(target)
}
async function openFamilyRecords(id: number, code: string) {
  await selectMember(id)
  if (memberId.value !== id) return
  filterCode.value = code
  openSubpage(code ? '健康记录' : '病历夹')
}
function editMember() {
  if (!member.value) return
  drawer.value = false
  memberPicker.value = false
  const { name, relation, birthday, note } = member.value
  memberForm.value = { name, relation, birthday, note }
  modal.value = '编辑健康资料'
}
async function logout() {
  await action(async () => {
    await api('/sessions', { method: 'DELETE' })
    user.value = null
    members.value = []
    memberId.value = 0
    navigate('小康')
  })
}
function navigate(target: string) {
  if (target !== page.value && medicalFolder.value?.confirmLeavingReview(() => navigate(target))) return
  parentPages.value = []
  showPage(target)
}
function openSubpage(target: string, reportId: number | null = null) {
  if (target === page.value) {
    showPage(target, 0, reportId)
    return
  }
  if (medicalFolder.value?.confirmLeavingReview(() => openSubpage(target, reportId))) return
  parentPages.value.push({ page: page.value, tab: bottomTab.value, scrollTop: mainElement.value?.scrollTop ?? 0 })
  showPage(target, 0, reportId)
}
function showPage(target: string, scrollTop = 0, reportId: number | null = null) {
  openedReport.value = reportId
  page.value = target
  drawer.value = false
  memberPicker.value = false
  error.value = ''
  nextTick(() => mainElement.value?.scrollTo({ top: scrollTop, behavior: 'instant' }))
}
function handleBack() {
  const dialog = Array.from(document.querySelectorAll<HTMLDialogElement>('dialog[open]')).at(-1)
  if (dialog) {
    if (dialog.dispatchEvent(new Event('cancel', { cancelable: true }))) dialog.close()
    return true
  }
  if (memberPicker.value || drawer.value || modal.value) {
    memberPicker.value = false
    drawer.value = false
    if (!busy.value) modal.value = ''
    return true
  }
  if (medicalFolder.value?.handleBack()) return true
  if (!user.value || !backTarget.value) return false
  const parent = parentPages.value.pop()
  if (parent) showPage(parent.page, parent.scrollTop)
  else navigate(backTarget.value)
  return true
}
const pages = [
  { title: '健康总览', icon: LayoutDashboard },
  { title: '健康设备', icon: HeartPulse },
  { title: '健康记录', icon: FolderHeart },
  { title: '病历夹', icon: FileText },
  { title: '慢病跟踪', icon: Activity },
  { title: '健康时间轴', icon: History },
  { title: '生活计划', icon: CalendarCheck },
  { title: '家庭成员', icon: Users },
  { title: '家庭对照', icon: Users },
]
const clock = ref(new Date())
const today = computed(() => clinicalDay(clock.value))
const readableDate = computed(() => clock.value.toLocaleDateString('zh-CN', { timeZone: 'Asia/Shanghai', month: 'long', day: 'numeric', weekday: 'long' }))
let clockTimer: ReturnType<typeof setInterval> | undefined
const error = ref('')
const notice = ref('')
const busy = ref(false)
const loading = ref(false)
const loadFailed = ref(false)
const modal = ref('')
const selectedCode = ref('ldl')
const condition = ref('')
const chartElement = ref<HTMLDivElement>()
let chart: EChartsType | undefined
let observer: ResizeObserver | undefined
let requestVersion = 0
const record = ref(emptyRecord())
const memberForm = ref({ name: '', relation: '家人', birthday: '', note: '' })
const grantForm = ref({ username: 'family', scope: 'supervise' })
const previewReport = ref<Report | null>(null)
const filterCode = ref('')
const canRead = computed(() => member.value?.scopes.includes('read'))
const canWrite = computed(() => member.value?.scopes.includes('write'))
const canManage = computed(() => member.value?.scopes.includes('manage'))
const canSupervise = computed(() => !!member.value?.scopes.includes('supervise'))
const conditions = computed(() => ['全部条件', ...new Set(observations.value.filter(o => o.code === selectedCode.value).map(o => o.condition))])
const trend = computed(() => observations.value.filter(o => o.analysis_eligible !== false && o.code === selectedCode.value && (condition.value === '全部条件' || o.condition === condition.value)).slice().reverse())
const filteredRecords = computed(() => observations.value.filter(o => !filterCode.value || o.code === filterCode.value))
const activePlans = computed(() => plans.value.filter(p => plannedOn(p, today.value)))
const care = ref<Care | null>(null)
const careError = ref('')
const careLoading = ref(false)
const carePages = ['健康总览', '健康洞察', '健康时间轴', '指标详情']
let careVersion = 0
async function loadOverviewCare() {
  if (!canRead.value || care.value || careLoading.value) return
  const version = ++careVersion
  careLoading.value = true
  careError.value = ''
  try {
    const result = await api(`/members/${memberId.value}/care`)
    if (version === careVersion && canRead.value) care.value = result
  } catch (cause) {
    if (version === careVersion) careError.value = (cause as Error).message
  } finally {
    if (version === careVersion) careLoading.value = false
  }
}
function invalidateCare() {
  careVersion++
  care.value = null
  careError.value = ''
  careLoading.value = false
}
watch(page, () => {
  if (carePages.includes(page.value)) void loadOverviewCare()
  if (page.value === '小康') loadedAnalysis.value = ''
})
watch(today, () => {
  invalidateCare()
  if (carePages.includes(page.value)) void loadOverviewCare()
})
const latestReport = computed(() => reports.value[0] || null)
const analysis = ref<SavedAnalysis | null>(null)
const analysisError = ref('')
const analysisLoading = ref(false)
const loadedAnalysis = ref('')
const analysisKey = computed(() => canRead.value && latestReport.value?.ocr_status === 'done'
  ? [memberId.value, latestReport.value.id, latestReport.value.revision].join(':') : '')
async function loadSavedAnalysis(signal?: AbortSignal) {
  const key = analysisKey.value
  if (!key || loadedAnalysis.value === key || analysisLoading.value) return
  analysisLoading.value = true
  analysisError.value = ''
  try {
    const result = await api(`/members/${memberId.value}/reports/${latestReport.value!.id}/saved-analysis`, { signal })
    if (key !== analysisKey.value || signal?.aborted) return
    analysis.value = result
    loadedAnalysis.value = key
  } catch (cause) {
    if (key === analysisKey.value && !signal?.aborted) analysisError.value = (cause as Error).message
  } finally {
    if (key === analysisKey.value && !signal?.aborted) analysisLoading.value = false
  }
}
watch(analysisKey, () => { analysis.value = null; analysisError.value = ''; loadedAnalysis.value = '' })
const insightVisible = computed(() => ['健康总览', '健康洞察'].includes(page.value))
watch([analysisKey, insightVisible], ([key, visible], _, cleanup) => {
  analysisLoading.value = false
  if (!key || !visible) return
  const controller = new AbortController()
  cleanup(() => controller.abort())
  void loadSavedAnalysis(controller.signal)
})
const insightRecord = computed(() => observations.value.find(row => row.measured_at.slice(0, 10) <= today.value))
const insightComparison = computed(() => {
  const latest = insightRecord.value
  return latest ? comparable(observations.value.filter(row => row.code === latest.code && row.measured_at.slice(0, 10) <= today.value)).slice(0, 2) : []
})
const insightSummary = computed(() => {
  const [recent, previous] = insightComparison.value
  if (recent && previous) return `${metricName(recent.code, catalog.value)}从 ${previous.value} 变为 ${recent.value} ${catalog.value[recent.code]?.unit || ''}，数值变化不直接代表疾病进展或治疗效果。`
  const row = insightRecord.value
  if (row) return `最近记录了${metricName(row.code, catalog.value)} ${row.value} ${catalog.value[row.code]?.unit || ''}（${row.measured_at.slice(0, 10)}）。继续记录可查看历史变化。`
  if (latestReport.value) return `最新报告为「${reportTitle(latestReport.value)}」。可以打开档案，核对报告日期和指标。`
  return '上传体检报告，获取健康洞察。'
})
const insightExcerpt = computed(() => {
  if (!analysis.value) return insightSummary.value
  const content = analysis.value.text.replace(/^[\s#>*-]+/gm, '').replace(/[*`_]/g, '').replace(/\s+/g, ' ').trim()
  return content.length > 105 ? content.slice(0, 105) + '…' : content
})
const insightSource = computed(() => analysis.value ? '已保存的 AI 报告解读 · ' + (latestReport.value?.report_date || '报告日期待确认')
  : analysisLoading.value ? '正在读取已保存解读' : insightRecord.value ? '依据已保存健康指标' : latestReport.value ? '依据最新归档报告' : '档案资料待补充')
const metricStorageKey = computed(() => user.value && memberId.value ? `xiaokang-metrics:${user.value.username}:${memberId.value}` : '')
const pinnedMetrics = ref([...defaultMetrics])
watch([metricStorageKey, catalog], () => {
  pinnedMetrics.value = [...defaultMetrics]
  try {
    const codes: unknown = JSON.parse(localStorage.getItem(metricStorageKey.value) || 'null')
    if (Array.isArray(codes)) {
      const available = [...new Set(codes.filter(code => typeof code === 'string' && (code === 'bp' || Object.hasOwn(catalog.value, code))))].slice(0, 4)
      if (available.length) pinnedMetrics.value = available
    }
  } catch { /* Private browsing may disable local preferences. */ }
}, { immediate: true })
function toggleMetric(code: string) {
  const exists = pinnedMetrics.value.includes(code)
  if ((exists && pinnedMetrics.value.length === 1) || (!exists && pinnedMetrics.value.length === 4)) return
  pinnedMetrics.value = exists ? pinnedMetrics.value.filter(item => item !== code) : [...pinnedMetrics.value, code]
  try { localStorage.setItem(metricStorageKey.value, JSON.stringify(pinnedMetrics.value)) } catch { /* Keep in-session selection. */ }
}
const allMetricCodes = computed(() => [...new Set([...defaultMetrics, ...pinnedMetrics.value, ...Object.keys(catalog.value)])].filter(code => code === 'bp' || catalog.value[code]))
const detailMetric = ref('')
const metricCodes = computed(() => detailMetric.value === 'bp' ? ['sbp', 'dbp'] : [detailMetric.value])
const detailRecords = computed(() => observations.value.filter(row => row.code === selectedCode.value))
const detailLimit = ref(25)
watch([selectedCode, memberId], () => { detailLimit.value = 25 })
const detailGoals = computed(() => care.value?.goals.filter(goal => goal.code === selectedCode.value && goal.state === 'active') || [])
function openMetric(code: string) {
  detailMetric.value = code
  selectedCode.value = code === 'bp' ? (observations.value.some(row => row.code === 'sbp') || !observations.value.some(row => row.code === 'dbp') ? 'sbp' : 'dbp') : code
  condition.value = conditions.value[0] || ''
  openSubpage('指标详情')
}
function openHealthReport(id: number) {
  openSubpage('病历夹', id)
}
function range(low: number | null, high: number | null) {
  return [low !== null ? '≥ ' + low : '', high !== null ? '≤ ' + high : ''].filter(Boolean).join(' · ')
}
const summary = computed(() => {
  const rows = trend.value
  if (rows.length < 2) return '同一指标至少需要两条记录，才能比较变化。'
  const unique = comparable(rows.slice().reverse())
  if (unique.length < 2 || unique.length !== rows.length) return '存在测量时间相同的记录，当前以散点显示，请核对历史明细。'
  const first = unique[unique.length - 1], last = unique[0]
  const delta = last.value - first.value
  const percent = first.value ? `，变化幅度 ${(delta / first.value * 100).toFixed(2)}%` : '；基线为零，不计算百分比'
  const limitation = knownCondition(condition.value) && condition.value !== '全部条件' ? `测量条件为“${condition.value}”。` : '测量条件未注明或包含不同条件，可比较数值，医学意义需结合条件判断。'
  return `从 ${first.measured_at.slice(0, 10)} 到 ${last.measured_at.slice(0, 10)}，${catalog.value[selectedCode.value]?.name}由 ${first.value} 变为 ${last.value} ${catalog.value[selectedCode.value]?.unit}，${delta >= 0 ? '增加' : '减少'} ${Math.abs(delta).toFixed(2)}${percent}。${limitation}数值变化不直接代表疾病进展或用药效果。`
})
function emptyRecord() {
  return { code: 'ldl', value: '', measured_at: today.value + 'T08:00', condition: '空腹', ref_low: '', ref_high: '', note: '', report_id: '' }
}
async function apiResponse(path: string, options: RequestInit = {}) {
  const response = await fetch('/api/v1' + path, {
    ...options,
    headers: options.body instanceof FormData ? options.headers : { 'Content-Type': 'application/json', ...options.headers },
  })
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    if (response.status === 401) {
      user.value = null
      requestVersion++
      clearMemberData()
      members.value = []
    }
    throw Object.assign(new Error(typeof body.detail === 'string' ? body.detail : '提交内容有误，请检查必填字段和数值范围'), { status: response.status })
  }
  return response
}
async function api(path: string, options: RequestInit = {}) {
  return (await apiResponse(path, options)).json()
}
async function action(task: () => Promise<void>) {
  busy.value = true
  error.value = ''
  notice.value = ''
  try { await task() } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
async function sessionRequest(path: '/me' | '/sessions' | '/login-challenges', options: RequestInit = {}) {
  const controller = new AbortController()
  const timeout = window.setTimeout(() => controller.abort(), 8000)
  try {
    return await api(path, { ...options, signal: controller.signal })
  } finally {
    window.clearTimeout(timeout)
  }
}
function clearLoginError() {
  loginError.value = undefined
}
function showLoginError(cause: unknown) {
  const failure = cause as Error & { status?: number }
  if (failure.status === 401) loginError.value = { field: 'credentials', message: '账号或密码错误，请核对后重试。' }
  else if (failure.status === 400) loginError.value = { field: 'captcha', message: failure.message }
  else if (failure.name === 'AbortError') loginError.value = { message: '服务器响应超时，请检查连接后重试。' }
  else if (failure instanceof TypeError) loginError.value = { message: '无法连接服务器，请确认服务已启动后重试。' }
  else loginError.value = { message: '登录服务暂时不可用，请稍后重试。' }
}
function requestLoginChallenge(): Promise<{ id: string; image: string }> {
  return sessionRequest('/login-challenges', { method: 'POST' })
}
async function login(credentials: { username: string; password: string; captcha_id: string; captcha_code: string }) {
  if (checkingSession.value || signingIn.value) return
  clearLoginError()
  signingIn.value = true
  try {
    user.value = await sessionRequest('/sessions', { method: 'POST', body: JSON.stringify(credentials) })
  } catch (cause) {
    showLoginError(cause)
    return
  } finally {
    signingIn.value = false
  }
  await action(initialize)
}
async function initialize() {
  catalog.value = await api('/catalog')
  members.value = await api('/members')
  const first = members.value[0]
  if (first) {
    memberId.value = first.id
    await loadMember()
  }
}
function clearMemberData() {
  observations.value = []; reports.value = []; plans.value = []; grants.value = []
  invalidateCare()
  openedReport.value = null
  previewReport.value = null
  requestedReport.value = null
  modal.value = ''
}
async function refreshPermissions() {
  if (!user.value || checkingPermissions) return
  checkingPermissions = true
  const account = user.value
  try {
    const updated: Member[] = await api('/members')
    if (user.value !== account) return
    const id = memberId.value
    const previousScopes = [...(member.value?.scopes || [])].sort().join(',')
    const current = updated.find(item => item.id === id)
    const nextScopes = [...(current?.scopes || [])].sort().join(',')
    members.value = updated
    if (current && previousScopes === nextScopes) return
    requestVersion++
    clearMemberData()
    loading.value = false
    if (!current) memberId.value = updated[0]?.id || 0
    if (memberId.value) await loadMember()
    else navigate('我的')
    notice.value = '成员访问权限已更新'
  } catch (cause) {
    if (user.value === account) error.value = (cause as Error).message
  } finally { checkingPermissions = false }
}
async function loadMember() {
  const version = ++requestVersion
  loading.value = true
  loadFailed.value = false
  error.value = ''
  clearMemberData()
  const id = memberId.value
  const scopes = member.value?.scopes || []
  try {
    const [data, files, tasks, permissions] = await Promise.all([
      scopes.includes('read') ? api(`/members/${id}/observations`) : [],
      scopes.includes('read') ? api(`/members/${id}/reports`) : [],
      scopes.includes('supervise') ? api(`/members/${id}/plans`) : [],
      scopes.includes('manage') ? api(`/members/${id}/grants`) : [],
    ])
    if (version !== requestVersion) return
    observations.value = data; reports.value = files; plans.value = tasks; grants.value = permissions
    planRefreshKey.value++
    condition.value = conditions.value[0] || ''
    if (scopes.includes('read') && carePages.includes(page.value)) void loadOverviewCare()
    if (!scopes.includes('read') && !['健康总览', '健康时间轴'].includes(page.value)) navigate(scopes.includes('export') ? '健康档案' : '生活计划')
  } catch (e) {
    if (version === requestVersion) {
      loadFailed.value = true
      error.value = (e as Error).message
    }
  }
  finally { if (version === requestVersion) loading.value = false }
}
function status(row?: Observation) {
  if (!row) return '暂无记录'
  if ((row.ref_low !== null && row.value < row.ref_low) || (row.ref_high !== null && row.value > row.ref_high)) return '超出报告参考范围'
  return row.ref_low !== null || row.ref_high !== null ? '报告参考范围内' : '已记录'
}
function showRecord(report?: Report, code?: string) {
  if (!canWrite.value && !report) return
  record.value = emptyRecord()
  if (code) {
    record.value.code = code
    record.value.condition = code === 'fbg' ? '空腹' : '未注明'
  }
  previewReport.value = report || null
  if (report) record.value.report_id = String(report.id)
  modal.value = canWrite.value ? '录入健康指标' : '查看报告原件'
}
async function saveRecord() {
  if (!canWrite.value) {
    error.value = '当前成员档案的编辑授权已变化，请重新确认权限后再录入。'
    return
  }
  await action(async () => {
    await api(`/members/${memberId.value}/observations`, { method: 'POST', body: JSON.stringify({
      ...record.value, value: Number(record.value.value),
      ref_low: record.value.ref_low === '' ? null : Number(record.value.ref_low),
      ref_high: record.value.ref_high === '' ? null : Number(record.value.ref_high),
      report_id: record.value.report_id ? Number(record.value.report_id) : null,
    }) })
    await loadMember(); notice.value = '健康指标已保存'
  })
}
async function saveMember() {
  await action(async () => {
    const editing = modal.value === '编辑健康资料'
    const result = await api(editing ? `/members/${memberId.value}` : '/members', { method: editing ? 'PUT' : 'POST', body: JSON.stringify(memberForm.value) })
    members.value = await api('/members')
    memberId.value = result.id
    await loadMember()
    notice.value = editing ? '健康资料已保存' : '成员档案已建立'
  })
}

async function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  const owner = member.value
  const account = user.value
  if (!files.length || !owner || !canWrite.value || !account || busy.value) return
  uploadProgress.value = `正在为${owner.name}归档 ${files.length} 份报告`
  await action(async () => {
    let saved = 0
    let reused = 0
    try {
      for (const file of files) {
        const form = new FormData()
        form.append('file', file)
        form.append('ocr_destination', 'https://api.deepseek.com')
        if (user.value !== account) break
        const result = await api(`/members/${owner.id}/reports`, { method: 'POST', body: form })
        if (result.duplicate) reused++
        else saved++
      }
    } finally {
      uploadProgress.value = ''
      if (user.value === account) {
        if (saved || reused) notice.value = [saved ? `已为${owner.name}归档 ${saved} 份新报告，等待 DeepSeek 识别` : '', reused ? `${owner.name}的 ${reused} 份报告已存在` : ''].filter(Boolean).join('；')
        if (memberId.value === owner.id) {
          await refreshReports().catch(() => { /* Keep the upload receipt if a refresh fails. */ })
          if (user.value === account && memberId.value === owner.id) openSubpage('病历夹')
        }
      }
    }
  })
}
async function refreshReports() {
  const id = memberId.value
  const version = requestVersion
  if (!id || !canRead.value) return
  const [result, records] = await Promise.all([api(`/members/${id}/reports`), api(`/members/${id}/observations`)])
  if (id === memberId.value && version === requestVersion && canRead.value) { reports.value = result; observations.value = records }
}
async function refreshConfirmedRecords() {
  const id = memberId.value
  const version = requestVersion
  try {
    const [records] = await Promise.all([api(`/members/${id}/observations`), refreshReports()])
    if (id !== memberId.value || version !== requestVersion || !canRead.value) return
    observations.value = records
    condition.value = conditions.value[0] || ''
    notice.value = '报告指标已确认入档，健康记录与趋势已更新'
  } catch (e) { error.value = '指标已保存，页面刷新未完成：' + (e as Error).message }
}
async function viewImportedTrend(code: string, measurementCondition: string) {
  await refreshConfirmedRecords()
  selectedCode.value = code
  await nextTick()
  condition.value = measurementCondition
  openSubpage('慢病跟踪')
}
async function checkin(plan: Plan, state: string, day = today.value) {
  if (busy.value || !canWrite.value) return
  if (plan.input_mode && plan.input_mode !== 'completion') {
    navigate('生活计划')
    return
  }
  await action(async () => {
    const version = requestVersion
    await api(`/members/${memberId.value}/plans/${plan.id}/logs/${day}`, { method: 'PUT', body: JSON.stringify({ state }) })
    if (version !== requestVersion || !canSupervise.value) return
    await refreshPlans()
    notice.value = '打卡已保存'
  })
}
async function refreshPlans() {
  const id = memberId.value
  const version = requestVersion
  const updated = await api(`/members/${id}/plans`)
  if (id !== memberId.value || version !== requestVersion || !member.value?.scopes.includes('supervise')) return
  plans.value = updated
  planRefreshKey.value++
}
async function viewCareTrend(code: string, measurementCondition?: string) {
  selectedCode.value = code
  await nextTick()
  if (measurementCondition) condition.value = measurementCondition
  openSubpage('慢病跟踪')
}
async function saveGrant() {
  await action(async () => {
    await api(`/members/${memberId.value}/grants`, { method: 'POST', body: JSON.stringify(grantForm.value) })
    await loadMember(); notice.value = '授权已保存'
  })
}
async function revoke(id: number) {
  await action(async () => {
    await api(`/members/${memberId.value}/grants/${id}`, { method: 'DELETE' })
    await loadMember(); notice.value = '授权已撤销'
  })
}
async function renderChart() {
  await nextTick()
  const element = chartElement.value
  if (!element) { observer?.disconnect(); chart?.dispose(); chart = undefined; return }
  if (chart?.getDom() !== element) {
    const { init } = await import('./health-chart')
    if (chartElement.value !== element) return
    if (chart?.getDom() !== element) { chart?.dispose(); chart = init(element) }
  }
  if (!chart) return
  observer?.disconnect()
  observer = new ResizeObserver(() => chart?.resize())
  observer.observe(element)
  const isComparable = comparable(trend.value.slice().reverse()).length === trend.value.length
  chart.setOption({
    grid: { left: 42, right: 24, top: 30, bottom: 34 },
    tooltip: {
      trigger: 'item',
      formatter: (point: unknown) => {
        const index = (point as { dataIndex: number }).dataIndex
        const row = trend.value[index]
        return row ? row.measured_at.replace('T', ' ') + '<br>' + row.value + ' ' + (catalog.value[selectedCode.value]?.unit || '') + '<br>' + (row.source_kind || '人工记录') : ''
      },
    },
    xAxis: { type: 'time', axisLine: { lineStyle: { color: '#dce7f5' } }, axisTick: { show: false }, axisLabel: { color: '#657489', formatter: (time: number) => clinicalDay(new Date(time)).slice(5) } },
    yAxis: { type: 'value', scale: true, splitLine: { lineStyle: { color: '#eaf0f9', type: 'dashed' } }, axisLabel: { color: '#7b91ae' } },
    series: [{ type: isComparable ? 'line' : 'scatter', smooth: false, data: trend.value.map(r => [observationTime(r.measured_at), r.value]), symbolSize: 8, itemStyle: { color: '#5365f5', borderColor: '#fff', borderWidth: 2 }, lineStyle: { width: 2.5 } }],
  }, true)
}
watch(selectedCode, () => { condition.value = conditions.value[0] || '' })
watch([page, trend, loading], renderChart, { deep: true })
onMounted(async () => {
  window.jiaheHandleBack = handleBack
  clockTimer = setInterval(() => { clock.value = new Date() }, 30000)
  reportPoll = setInterval(() => {
    if (user.value && reports.value.some(report => ['queued', 'processing', 'analyzing'].includes(report.ocr_status))) {
      refreshReports().catch(() => { /* A later poll retries transient failures. */ })
    }
  }, 2000)
  permissionPoll = setInterval(() => { void refreshPermissions() }, 30000)
  window.addEventListener('focus', refreshPermissions)
  try {
    user.value = await sessionRequest('/me')
  } catch (cause) {
    if ((cause as { status?: number }).status !== 401) showLoginError(cause)
  } finally {
    checkingSession.value = false
  }
  if (user.value) await action(initialize)
})
onUnmounted(() => {
  delete window.jiaheHandleBack
  requestVersion++
  chart?.dispose(); observer?.disconnect()
  clearInterval(reportPoll); clearInterval(permissionPoll)
  clearInterval(clockTimer)
  window.removeEventListener('focus', refreshPermissions)
})
</script>

<template>
  <LoginPage v-if="!user" :checking="checkingSession" :submitting="signingIn" :error="loginError"
    :can-open-server-settings="!!openServerSettings"
    :request-challenge="requestLoginChallenge"
    @submit="login" @edit="clearLoginError" @server-settings="openServerSettings?.()" />
  <div v-else class="app-shell">
    <div v-if="drawer" class="drawer-overlay" @click.self="drawer = false">
    <aside class="sidebar">
      <button class="icon-btn drawer-close" aria-label="关闭菜单" @click="drawer = false"><X :size="23" /></button>
      <div class="brand"><HeartPulse :size="30" /><strong>家和</strong><span>家庭健康档案</span></div>
      <p class="nav-label">我的家庭</p>
      <MemberSwitcher class="drawer-member-switcher" add-label="添加家人" :members="members" :selected-id="memberId" :disabled="busy || loading" @select="selectMember" @add="addMember" @edit="editMember" />
      <nav><button :class="{ active: page === '小康' }" @click="navigate('小康')"><MessageCircle :size="20" />询问小康</button><button v-for="item in pages" :key="item.title" :class="{ active: page === item.title }" @click="navigate(item.title)"><component :is="item.icon" :size="20" />{{ item.title }}</button></nav>
      <div class="sidebar-note"><ShieldCheck :size="22" /><b>每位家人，独立的档案</b><p>成员资料按授权范围访问，记录保存在本地。</p></div>
      <div class="account"><span class="avatar small">{{ user.name[0] }}</span><div><b>{{ user.name }}</b><small>{{ user.username }}</small></div><button class="icon-btn" aria-label="退出登录" @click="action(async () => { await api('/sessions', { method: 'DELETE' }); user = null; members = []; memberId = 0 })"><LogOut :size="18" /></button></div>
    </aside>
    </div>
    <main ref="mainElement" :class="{ 'health-main': bottomTab === '健康' && pageTab === '健康' }">
      <XiaokangChat v-if="page === '小康'" :member-id="memberId" :member-name="member?.name || ''" :member-relation="member?.relation" :can-read="!!canRead" :can-write="!!canWrite" :reports="reports" :requested-report="requestedReport" :loading="loading" :request="api" :request-response="apiResponse" @navigate="navigate" @members="memberPicker = true" @record="canWrite ? showRecord() : navigate('健康记录')" @uploaded="refreshReports" @analyzed="requestedReport = null" @open-report="openHealthReport" />
      <input ref="folderUploadInput" type="file" accept=".pdf,.png,.jpg,.jpeg" multiple hidden aria-label="病历夹文件上传" @change="upload">
      <header v-if="healthLanding" class="health-topbar">
        <h1><button :aria-current="page === '健康总览' ? 'page' : undefined" @click="navigate('健康总览')">健康</button></h1>
        <button class="health-device-tab" :aria-current="page === '健康设备' ? 'page' : undefined" @click="navigate('健康设备')">设备</button>
        <button class="health-settings" aria-label="设置" @click="openSubpage('设置')"><Settings :size="22" /></button>
      </header>
      <header v-else-if="healthSecondary" class="health-topbar health-subpage"><button class="health-settings" :aria-label="'返回' + backTarget" @click="handleBack"><ArrowLeft :size="20" /></button><h1>{{ page === '指标详情' ? metricName(detailMetric, catalog) : page }}</h1></header>
      <header v-else-if="page === '生活计划'" class="topbar plan-page-header">
        <h1>生活计划</h1>
        <button v-if="member" class="plan-member-button" :disabled="busy || loading" aria-label="切换家庭成员"
          aria-haspopup="dialog" :aria-expanded="memberPicker" @click="memberPicker = true">
          <MemberAvatar :member-id="member.id" :relation="member.relation" /><span>{{ member.name }}</span><ChevronDown :size="15" />
        </button>
      </header>
      <header v-else-if="page !== '小康'" class="topbar">
        <button v-if="backTarget" class="icon-btn page-back" :aria-label="'返回' + backTarget" @click="handleBack"><ArrowLeft :size="23" /></button>
        <div class="breadcrumb">{{ page }}</div>
        <button v-if="pageTab === '健康' && bottomTab !== '我的'" class="icon-btn" aria-label="打开功能菜单" @click="drawer = true"><Menu :size="24" /></button>
      </header>
      <MemberSwitcher v-if="showMemberSwitcher" class="page-member-switcher" :members="members" :selected-id="memberId" :disabled="busy || loading" @select="selectMember" @add="addMember" @edit="editMember" />
      <div v-if="page !== '小康'" class="workspace" :class="{ 'health-workspace': healthLanding || healthSecondary }">
        <nav v-if="bottomTab === '健康' && pageTab === '健康' && !healthLanding && !healthSecondary" class="health-tabs" aria-label="健康档案页面"><button v-for="title in ['健康总览', '健康设备', '病历夹', '健康记录', '慢病跟踪']" :key="title" :class="{ selected: page === title }" @click="navigate(title)">{{ title.replace('健康总览', '总览').replace('健康设备', '设备').replace('健康记录', '记录').replace('慢病跟踪', '趋势') }}</button></nav>
        <div v-if="error" class="message error" role="alert">{{ error }}<button class="icon-btn" @click="error = ''"><X :size="16" /></button></div>
        <p v-if="uploadProgress" class="message" role="status">{{ uploadProgress }}</p>
        <div v-if="notice" class="message success" role="status">{{ notice }}<button class="icon-btn" @click="notice = ''"><X :size="16" /></button></div>
        <div v-if="!healthLanding && !healthSecondary && !['病历夹', '我的', '健康档案', '设置', '家庭对照', '健康记忆', '生活计划', 'RAG 检索调试'].includes(page)" class="page-heading"><div><p class="eyebrow">{{ readableDate }}</p><h1>{{ page === '健康总览' ? '照顾好每一天。' : page }}</h1><p class="muted">{{ member?.name }}的健康档案 <span class="dot">·</span> {{ member?.note }}</p></div><div class="actions"><label v-if="canWrite" class="button secondary upload"><Upload :size="17" />上传报告<input type="file" accept=".pdf,.png,.jpg,.jpeg" :disabled="busy" aria-describedby="overview-upload-note" @change="upload"></label><small v-if="canWrite" id="overview-upload-note" class="muted">报告原图将上传至云端识别。</small><button v-if="canWrite" class="primary" :disabled="busy || loading" @click="showRecord()"><Plus :size="18" />记录健康数据</button></div></div>
        <p v-if="loading" class="empty" role="status">正在读取成员档案…</p>
        <p v-else-if="loadFailed" class="empty">成员档案加载失败。<button class="health-link" @click="loadMember">重新加载</button></p>
        <template v-else-if="member">
          <HealthHub v-if="page === '健康设备'" :key="'devices-' + memberId" :member-id="memberId" :member-name="member.name" :can-read="!!canRead" :request="api" />
          <template v-if="carePages.includes(page) && canRead">
            <p v-if="careError" class="message error" role="alert">复查与医生目标加载失败。<button class="health-link" @click="loadOverviewCare">重试</button></p>
            <p v-else-if="careLoading && page !== '健康总览'" role="status" class="health-state">正在读取复查与医生目标…</p>
          </template>
          <HealthOverview v-if="page === '健康总览'" :key="memberId" :member-name="member.name" :day="today" :date-label="readableDate"
            :catalog="catalog" :records="observations" :plans="activePlans" :care="care" :care-pending="careLoading" :can-read="!!canRead" :can-write="!!canWrite" :can-supervise="canSupervise"
            :pinned="pinnedMetrics" :busy="busy" :insight="insightExcerpt" :insight-source="insightSource" :has-insight="!!(insightRecord || latestReport || analysisError)" :has-report="!!latestReport"
            @navigate="openLinkedPage" @metric="openMetric" @upload="folderUploadInput?.click()" @checkin="checkin($event, '完成', today)" />
          <HealthTimeline v-if="page === '健康时间轴'" :key="memberId" :day="today" :catalog="catalog" :records="canRead ? observations : []" :reports="canRead ? reports : []"
            :plans="canSupervise ? plans : []" :care="canRead ? care : null" @report="openHealthReport" @metric="openMetric" @navigate="openLinkedPage" />
          <section v-if="page === '健康洞察' && canRead" class="health-panel health-detail health-insight-detail">
            <div class="health-card-heading"><span class="health-icon health-ai-icon"><HeartPulse :size="22" /></span><div><h2>小康健康洞察</h2><p>{{ insightSource }}</p></div></div>
            <p v-if="analysisError" class="message error" role="alert">已保存解读读取失败。<button class="health-link" @click="loadSavedAnalysis()">重试</button></p>
            <template v-if="analysis"><MarkdownMessage :content="analysis.text" /><p v-if="analysis.created_at" class="health-state">解读保存于 {{ clinicalDay(new Date(analysis.created_at)) }}</p><hr></template>
            <h3>档案摘要</h3><p>{{ insightSummary }}</p>
            <ul class="health-source-list">
              <li v-if="latestReport"><button class="health-link" @click="openHealthReport(latestReport.id)">体检报告 · {{ reportTitle(latestReport) }}<ChevronRight :size="15" /></button><small>报告日期 {{ latestReport.report_date || '待确认' }}</small></li>
              <li v-for="row in (insightComparison.length ? insightComparison : insightRecord ? [insightRecord] : [])" :key="row.id">
                <button class="health-link" @click="openMetric(row.code)">{{ metricName(row.code, catalog) }} · 记录 #{{ row.id }}<ChevronRight :size="15" /></button><small>测量日期 {{ row.measured_at.slice(0, 10) }}</small>
              </li>
              <li v-if="care?.goals.some(goal => goal.state === 'active')"><button class="health-link" @click="openSubpage('慢病跟踪')">查看已保存医生目标<ChevronRight :size="15" /></button></li>
              <li v-if="care?.followups.length"><button class="health-link" @click="openSubpage('复查提醒')">查看当前成员的复查安排与完成记录<ChevronRight :size="15" /></button></li>
              <li v-if="canSupervise && activePlans.length"><button class="health-link" @click="navigate('生活计划')">今日计划 · {{ activePlans.filter(plan => plan.logs.some(log => log.day === today && log.state === '完成')).length }}/{{ activePlans.length }} 项已完成<ChevronRight :size="15" /></button></li>
            </ul>
            <p v-if="analysis" class="health-state">AI 报告解读供查阅。诊断与用药调整请以医生评估和医嘱为准。</p>
            <button v-else-if="latestReport?.ocr_status === 'done'" class="health-link" @click="openHealthReport(latestReport.id)">在报告详情中解读<ArrowUpRight :size="16" /></button>
          </section>
          <section v-if="page === '全部指标' && canRead" class="health-detail">
            <details class="health-panel health-pin-settings">
              <summary><SlidersHorizontal :size="17" /> 自定义首页指标</summary>
              <p class="health-state">选择 1 至 4 项 · 已选 {{ pinnedMetrics.length }} 项</p>
              <div><button v-for="code in allMetricCodes" :key="code" :aria-pressed="pinnedMetrics.includes(code)" :disabled="pinnedMetrics.includes(code) ? pinnedMetrics.length === 1 : pinnedMetrics.length === 4" @click="toggleMetric(code)">{{ metricName(code, catalog) }}<template v-if="code.startsWith('lpa')">（{{ catalog[code].unit }}）</template></button></div>
            </details>
            <div class="health-group-heading"><h2>全部指标</h2><button class="health-link" @click="filterCode = ''; openSubpage('健康记录')">健康记录 <ChevronRight :size="15" /></button></div>
            <div class="health-card-grid"><HealthMetricCard v-for="code in allMetricCodes" :key="code" :code="code" :catalog="catalog" :records="observations" @open="openMetric" /></div>
          </section>
          <div v-if="page === '指标详情' && canRead" class="health-detail">
            <section class="health-panel">
              <div class="health-card-heading"><div><h2>指标趋势</h2><p>按测量时间和条件查看</p></div><button v-if="canWrite" class="health-link" :disabled="busy" @click="showRecord(undefined, selectedCode)"><Plus :size="17" />新增记录</button></div>
              <div class="health-detail-controls"><select v-if="metricCodes.length > 1" v-model="selectedCode" aria-label="选择血压指标"><option v-for="code in metricCodes" :key="code" :value="code">{{ metricName(code, catalog) }}</option></select><select v-if="conditions.length > 1" v-model="condition" aria-label="选择测量条件"><option v-for="choice in conditions" :key="choice">{{ choice }}</option></select><small>{{ catalog[selectedCode]?.unit }}</small></div>
              <div v-if="trend.length > 1" ref="chartElement" class="chart" role="img" :aria-label="metricName(selectedCode, catalog) + '历史趋势'"></div>
              <p v-else class="health-state">{{ trend.length ? '有两条及以上同条件记录时显示趋势。' : '暂无测量记录。' }}</p>
              <p v-if="trend.length > 1" class="health-state">{{ summary }}</p>
            </section>
            <section v-if="detailGoals.length" class="health-panel"><h2>医生目标</h2><ul class="health-source-list"><li v-for="goal in detailGoals" :key="goal.id"><b>{{ range(goal.low, goal.high) }} {{ catalog[selectedCode]?.unit }}</b><small>{{ goal.condition }} · {{ goal.source }} · {{ goal.goal_date }}</small></li></ul></section>
            <section class="health-panel">
              <div class="health-card-heading"><div><h2>历史记录</h2><p>共 {{ detailRecords.length }} 条</p></div></div>
              <ul v-if="detailRecords.length" class="health-source-list"><li v-for="row in detailRecords.slice(0, detailLimit)" :key="row.id">
                <b>{{ row.value }} {{ catalog[row.code]?.unit }}</b><small>测量于 {{ row.measured_at.replace('T', ' ') }} · {{ row.condition }}</small>
                <small v-if="range(row.ref_low, row.ref_high)">{{ row.report_id ? '报告参考范围' : '随记录填写的范围' }} {{ range(row.ref_low, row.ref_high) }}</small>
                <small v-if="row.note">{{ row.note }}</small>
                <button v-if="row.report_id && reports.some(report => report.id === row.report_id)" class="health-link" @click="openHealthReport(row.report_id)">报告 #{{ row.report_id }} <ChevronRight :size="15" /></button>
                <a v-else-if="row.report_id" :href="'/api/v1/members/' + memberId + '/reports/' + row.report_id + '/file'" target="_blank" rel="noopener">来源报告 #{{ row.report_id }}</a>
                <small v-else>手动记录 #{{ row.id }}</small>
              </li></ul>
              <p v-else class="health-state">还没有这个指标的记录。</p>
              <button v-if="detailRecords.length > detailLimit" class="health-link" @click="detailLimit += 25">显示更多记录</button>
            </section>
          </div>
          <HealthMemories v-if="page === '健康记忆'" :key="memberId" :member-id="memberId" :member-name="member.name" :can-read="!!canRead" :request="api" />
          <FamilyComparison v-if="page === '家庭对照'" :members="members" :member-id="memberId" :request="api" @records="openFamilyRecords" />
          <MyAccount v-if="['我的', '健康档案', '设置'].includes(page)" :page="page" :user="user" :member="member" :members="members" :reports="reports" :busy="busy || loading" :request="api" @navigate="openLinkedPage" @edit="editMember" @upload="folderUploadInput?.click()" @logout="logout" />
          <RagDebug v-if="page === 'RAG 检索调试' && canManage" :key="memberId" :member-id="memberId" :reports="reports" :request="api" />
          <p v-if="page === 'RAG 检索调试' && !canManage" class="empty">请切换到你管理的成员档案。</p>
          <button v-if="page === '设置' && openServerSettings" type="button" class="secondary" @click="openServerSettings()">服务器设置</button>
          <MedicalFolder ref="medicalFolder" v-if="page === '病历夹' && canRead" :key="memberId" :open-id="openedReport" :reports="reports" :member-id="memberId" :member-name="member.name" :can-write="!!canWrite" :request="api" @refresh="refreshReports" @upload="folderUploadInput?.click()" @record="showRecord" @analyze="analyzeReport" @confirmed="refreshConfirmedRecords" @trend="viewImportedTrend" />
          <ChronicCare v-if="page === '慢病跟踪' || page === '复查提醒'" :followups-only="page === '复查提醒'" :key="page + memberId" :member-id="memberId" :can-read="!!canRead" :can-write="!!canWrite" :request="api" @trend="viewCareTrend" @changed="invalidateCare" />
          <div v-if="page === '慢病跟踪' && canRead" class="analysis-grid full">
            <section class="card trend-card"><div class="section-heading"><div><h2>健康指标趋势</h2><p class="muted">按实际测量日期排列</p></div><select v-model="selectedCode" aria-label="趋势指标"><option v-for="(item, code) in catalog" :key="code" :value="code">{{ item.name }}{{ String(code).startsWith('lpa') ? '（' + item.unit + '）' : '' }}</option></select></div><div class="chart-toolbar"><span>{{ catalog[selectedCode]?.unit }}</span><select v-if="conditions.length" v-model="condition" aria-label="测量条件"><option v-for="c in conditions" :key="c">{{ c }}</option></select></div><div v-if="trend.length" ref="chartElement" class="chart"></div><p v-else class="empty">录入指标后，在这里查看历史变化。</p><div class="summary"><span class="summary-icon"><Activity :size="18" /></span><div><b>记录变化摘要</b><p>{{ summary }}</p><small>根据已保存健康记录计算</small></div></div><div v-if="page === '慢病跟踪'" class="evidence"><h3>摘要来源</h3><button v-for="row in trend" :key="row.id" @click="filterCode = row.code; openSubpage('健康记录')">{{ row.measured_at.replace('T', ' ') }} · {{ row.value }} {{ catalog[row.code]?.unit }} · 记录 #{{ row.id }}<ChevronRight :size="16" /></button></div></section>
          </div>
          <RecordReports v-if="page === '健康记录' && canRead" :key="memberId" :reports="reports" :member-id="memberId" @open="showRecord" />
          <section v-if="page === '健康记录' && canRead" class="card records-card"><div class="section-heading"><div><h2>指标时间线</h2><p class="muted">共 {{ filteredRecords.length }} 条记录</p></div><select v-model="filterCode" aria-label="筛选指标"><option value="">全部指标</option><option v-for="(item, code) in catalog" :key="code" :value="code">{{ item.name }}{{ String(code).startsWith('lpa') ? '（' + item.unit + '）' : '' }}</option></select></div><div class="table-wrap"><table><thead><tr><th>测量时间</th><th>指标</th><th>结果</th><th>测量条件</th><th>来源与备注</th></tr></thead><tbody><tr v-for="row in filteredRecords" :key="row.id"><td>{{ row.measured_at.replace('T', ' ') }}</td><td>{{ catalog[row.code]?.name }}</td><td><b>{{ row.value }}</b> {{ catalog[row.code]?.unit }}<small class="block">{{ status(row) }}</small></td><td>{{ row.condition }}</td><td><a v-if="row.report_id" :href="`/api/v1/members/${memberId}/reports/${row.report_id}/file`" target="_blank" rel="noopener">报告 #{{ row.report_id }} ↗</a><span v-else>手动录入 #{{ row.id }}</span><small class="block">{{ row.source_kind || '人工记录' }} · {{ row.note }}</small></td></tr></tbody></table></div><p v-if="!filteredRecords.length" class="empty">暂无指标记录</p></section>
          <PlanCenter v-if="page === '生活计划'" :key="memberId" :member-id="memberId"
            :today="today" :plans="plans" :can-read="!!canRead" :can-write="!!canWrite"
            :can-supervise="canSupervise" :request="api" :refresh="refreshPlans"
            :refresh-key="planRefreshKey" @reports="navigate('病历夹')" />
          <template v-if="page === '家庭成员'"><div class="section-heading"><h2>家庭档案</h2><button class="health-link" @click="openSubpage('家庭对照')">家庭健康对照 <ChevronRight :size="15" /></button><button class="secondary" @click="memberForm = { name: '', relation: '家人', birthday: '', note: '' }; modal = '添加家庭成员'"><Plus :size="18" />添加成员</button></div><div class="member-grid"><button v-for="m in members" :key="m.id" class="card member-card" :class="{ selected: m.id === memberId }" @click="selectMember(m.id)"><span class="avatar">{{ m.name[0] }}</span><h2>{{ m.name }}</h2><p>{{ m.relation }} · {{ m.birthday }}</p><small>{{ m.note }}</small></button></div><section v-if="canManage" class="card grants-card"><div class="section-heading"><div><h2>{{ member.name }}的访问授权</h2><p class="muted">授权给指定账号，各项权限独立生效。</p></div><ShieldCheck :size="23" /></div><form class="grant-form" @submit.prevent="saveGrant"><input v-model="grantForm.username" aria-label="授权账号" placeholder="账号" required><select v-model="grantForm.scope" aria-label="授权范围"><option value="supervise">查看计划监督</option><option value="read">查看健康资料</option><option value="write">维护健康记录</option><option value="export">导出复诊资料</option></select><button class="primary" :disabled="busy">添加授权</button></form><div v-for="grant in grants" :key="grant.id" class="grant-row"><span>{{ grant.username }} · {{ { supervise: '查看计划监督', read: '查看健康资料', write: '维护健康记录', export: '导出资料' }[grant.scope] || grant.scope }}</span><button class="text-link" :disabled="busy" @click="revoke(grant.id)">撤销授权</button></div><p v-if="!grants.length" class="muted">尚未授权给其他账号。</p></section></template>
          <p v-if="!canRead && !['健康总览', '健康时间轴', '生活计划', '家庭成员', '我的', '健康档案', '设置', '家庭对照', '健康记忆', '生活计划'].includes(page)" class="empty">此账号拥有计划监督权限，可前往生活计划查看执行情况。</p>
        </template>
        <footer v-if="!healthLanding && !healthSecondary" class="workspace-footer">家庭健康档案 · 本地开发版</footer>
      </div>
    </main>
    <nav class="bottom-navigation" aria-label="主导航">
      <button :class="{ selected: bottomTab === '小康' }" :aria-current="bottomTab === '小康' ? 'page' : undefined" @click="navigate('小康')"><MessageCircle :size="25" /><span>小康</span></button>
      <button :class="{ selected: bottomTab === '健康' }" :aria-current="bottomTab === '健康' ? 'page' : undefined" @click="navigate('健康总览')"><HeartPulse :size="25" /><span>健康</span></button>
      <button :class="{ selected: bottomTab === '计划' }" :aria-current="bottomTab === '计划' ? 'page' : undefined" @click="navigate('生活计划')"><CalendarCheck :size="25" /><span>计划</span></button>
      <button :class="{ selected: bottomTab === '我的' }" :aria-current="bottomTab === '我的' ? 'page' : undefined" @click="navigate('我的')"><UserRound :size="25" /><span>我的</span></button>
    </nav>
    <div v-if="memberPicker" class="member-picker-backdrop" @click.self="memberPicker = false" @keydown.esc="memberPicker = false"><section class="member-picker" :class="{ 'plan-member-picker': page === '生活计划' }" role="dialog" aria-modal="true" aria-label="选择家庭成员"><header><h2>切换家庭成员</h2><button class="icon-btn" aria-label="关闭成员选择" autofocus @click="memberPicker = false"><X :size="22" /></button></header><p>{{ page === '生活计划' ? '选择要查看计划的家庭成员' : '选择小康正在查看的家人档案' }}</p><MemberSwitcher :members="members" :selected-id="memberId" :disabled="busy || loading" @select="selectMember" @add="addMember" @edit="editMember" /></section></div>
    <div v-if="modal" class="modal-backdrop" @click.self="!busy && (modal = '')"><section class="modal" :class="{ 'with-preview': previewReport }" role="dialog" aria-modal="true" :aria-label="modal"><div class="section-heading"><h2>{{ modal }}</h2><button class="icon-btn" :disabled="busy" aria-label="关闭" @click="modal = ''"><X :size="22" /></button></div><p class="muted">当前成员 · {{ member?.name }}</p><p v-if="error" class="error" role="alert">{{ error }}</p><div class="modal-content"><div v-if="previewReport" class="report-preview"><a :href="`/api/v1/members/${memberId}/reports/${previewReport.id}/file`" target="_blank" rel="noopener">新窗口查看原件 ↗</a><iframe v-if="!androidHost" :src="`/api/v1/members/${memberId}/reports/${previewReport.id}/file`" title="报告原件"></iframe><p class="muted">{{ canWrite ? '指标请对照原件录入并核对。' : '当前账号可查看报告原件。' }}</p></div>
      <form v-if="modal === '录入健康指标'" class="edit-form" @submit.prevent="saveRecord"><p v-if="!canWrite" class="error" role="alert">当前账号没有此成员的健康记录编辑权限。</p><label>指标项目<select v-model="record.code" :disabled="!canWrite"><option v-for="(item, code) in catalog" :key="code" :value="code">{{ item.name }}（{{ item.unit }}）</option></select></label><div class="form-row"><label>测量结果<input v-model="record.value" type="number" min="0.0001" step="any" required :disabled="!canWrite"></label><label>测量时间<input v-model="record.measured_at" type="datetime-local" required :disabled="!canWrite"></label></div><label>测量条件<input v-model="record.condition" required maxlength="64" placeholder="如空腹、晨起、餐后2小时" :disabled="!canWrite"></label><div class="form-row"><label>报告参考下限（选填）<input v-model="record.ref_low" type="number" min="0" step="any" :disabled="!canWrite"></label><label>报告参考上限（选填）<input v-model="record.ref_high" type="number" min="0" step="any" :disabled="!canWrite"></label></div><label>备注<textarea v-model="record.note" maxlength="500" rows="2" :disabled="!canWrite"></textarea></label><button class="primary wide" :disabled="busy || !canWrite">{{ busy ? '保存中…' : '确认并保存指标' }}</button></form>
      <form v-if="modal === '添加家庭成员' || modal === '编辑健康资料'" class="edit-form" @submit.prevent="saveMember"><label>姓名<input v-model="memberForm.name" maxlength="64" required></label><label>与我的关系<input v-model="memberForm.relation" maxlength="32" required></label><label>出生日期<input v-model="memberForm.birthday" type="date" :max="today" required></label><label>档案备注<textarea v-model="memberForm.note" maxlength="500"></textarea></label><button class="primary wide" :disabled="busy">{{ modal === '编辑健康资料' ? '保存资料' : '建立档案' }}</button></form>
    </div></section></div>
  </div>
</template>
