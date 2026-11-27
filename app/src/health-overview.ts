export type Observation = {
  id: number; code: string; value: number; measured_at: string; condition: string
  ref_low: number | null; ref_high: number | null; note: string; report_id: number | null
  data_state?: 'ocr' | 'confirmed' | 'suspicious' | 'corrected'; source_kind?: string
  analysis_eligible?: boolean
}
export type PlanMode = 'completion' | 'record' | 'yes_no' | 'number' | 'count' | 'blood_pressure'
export type PlanSchedule = { weekdays?: number | null; reminder_time?: string | null }
export const planModeLabels: Record<PlanMode, string> = {
  completion: '是否完成', record: '记录详情', yes_no: '是或否', number: '录入数值', count: '记录次数', blood_pressure: '血压双值',
}
export const weekdayLabels = ['一', '二', '三', '四', '五', '六', '日']
export const frequencyLabel = (mask?: number | null) => !mask || mask === 127
  ? '每日' : '每周' + weekdayLabels.filter((_, index) => mask & (1 << index)).join('、')

export type PlanLog = {
  day: string; state: string; amount?: number | null; unit?: string | null; note?: string | null
  systolic?: number | null; diastolic?: number | null
  answer?: boolean | null; goal_met?: boolean | null
  revision?: number; submitted_at?: string | null; updated_at?: string | null
}
export type PlanStats = {
  total: number; scheduled: number; done: number; partial: number; missed: number
  skipped: number; blank: number; record_rate?: number | null; recorded?: number
  goal_rate?: number | null; goal_met?: number; goal_assessed?: number; rate: number | null; progress: number | null
}
export type Plan = PlanSchedule & {
  id: number; title: string; kind: string; start: string; end: string; note: string
  input_mode?: PlanMode | null; target_amount?: number | null; target_unit?: string | null; basis?: string | null; wizard_draft_id?: number | null
  continued_at?: string
  status?: 'active' | 'paused' | 'upcoming' | 'ended' | 'archived'
  pauses?: [string, string | null][]; ended_on?: string | null; revision?: number
  statistics?: PlanStats; logs: PlanLog[]
}
export const plannedOn = (plan: Plan, day: string) =>
  day >= plan.start && day <= plan.end && (!plan.ended_on || day <= plan.ended_on) &&
  (!plan.weekdays || Boolean(plan.weekdays & (1 << ((new Date(day + 'T12:00:00Z').getUTCDay() + 6) % 7)))) &&
  !plan.pauses?.some(([start, end]) => day >= start && (!end || day < end))

export type Catalog = Record<string, { name: string; unit: string; group: string }>
export type Care = {
  today: string
  followups: { id: number; title: string; due_date: string; state: string; completed_at: string | null }[]
  goals: { id: number; code: string; condition: string; goal_date: string; state: string; low: number | null; high: number | null; source: string }[]
}
export type SavedAnalysis = { text: string; created_at: string | null }

export const planKinds = ['运动', '饮食', '血压记录', '空腹血糖记录', '血脂记录', '体重记录', '用药', '健康记录', '作息']
export const recordKinds: Record<string, string[]> = {
  血压记录: ['sbp', 'dbp'], 空腹血糖记录: ['fbg'], 血脂记录: ['ldl', 'hdl', 'tg', 'tc', 'apob', 'lpa', 'lpa_nmol', 'lpa_mg_l'], 体重记录: ['weight'],
}
export const defaultMetrics = ['bp', 'fbg', 'ldl', 'weight']
export const clinicalDay = (date = new Date()) => date.toLocaleDateString('sv-SE', { timeZone: 'Asia/Shanghai' })
export const observationTime = (value: string) => Date.parse((value.length === 10 ? value + 'T00:00' : value) + '+08:00')
export const doneOn = (plan: Plan, day: string) => plan.logs.some(log => log.day === day && log.state === '完成')
export const knownCondition = (condition: string) => !['', '未注明', '未知'].includes(condition)
export function hasPlannedRecord(kind: string, records: Observation[], day: string) {
  const codes = recordKinds[kind]
  if (!codes) return false
  const rows = records.filter(row => row.measured_at.slice(0, 10) === day)
  if (kind === '血压记录') return metricResult('bp', rows).rows.length > 0
  return rows.some(row => codes.includes(row.code))
}
export function metricName(code: string, catalog: Catalog) {
  return code === 'bp' ? '血压' : code === 'ldl' ? 'LDL-C' : catalog[code]?.name || code
}
export function metricResult(code: string, records: Observation[]) {
  const rows = records.filter(row => row.analysis_eligible !== false && row.code === (code === 'bp' ? 'sbp' : code))
  if (code !== 'bp') return { rows, paired: [] as Observation[] }
  const key = (row: Observation) => JSON.stringify([row.measured_at, row.condition, row.report_id])
  const upperCounts = new Map<string, number>()
  const lower = new Map<string, Observation | null>()
  for (const row of rows) upperCounts.set(key(row), (upperCounts.get(key(row)) || 0) + 1)
  for (const row of records) {
    if (row.code === 'dbp') lower.set(key(row), lower.has(key(row)) ? null : row)
  }
  const pairs = rows.flatMap(row => {
    const match = lower.get(key(row))
    return match && upperCounts.get(key(row)) === 1 ? [{ row, lower: match }] : []
  })
  return { rows: pairs.map(pair => pair.row), paired: pairs.map(pair => pair.lower) }
}
export function comparable(rows: Observation[]) {
  const first = rows[0]
  if (!first) return []
  const sameCondition = rows.filter(row => row.code === first.code && row.analysis_eligible !== false)
  // Same timestamp with multiple records has no single comparable value.
  const counts = new Map<string, number>()
  for (const row of sameCondition) counts.set(row.measured_at, (counts.get(row.measured_at) || 0) + 1)
  if (counts.get(first.measured_at) !== 1) return []
  return sameCondition.filter(row => counts.get(row.measured_at) === 1)
}
export function formatDelta(delta: number) {
  return (delta > 0 ? '+' : '') + Number(delta.toFixed(2))
}
