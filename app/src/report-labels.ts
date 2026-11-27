type LabelledReport = { test_name?: string; test_name_source?: string; ocr_status: string }

export function reportTitle(report: LabelledReport) {
  if (report.test_name?.trim()) return report.test_name
  return ['queued', 'processing', 'analyzing'].includes(report.ocr_status) ? '正在识别检测项目' : '检测名称待确认'
}

export function reportTitleSource(report: LabelledReport) {
  if (!report.test_name) return '可在详情补充检测名称'
  if (report.test_name_source === 'manual') return '手动备注'
  if (report.test_name_source === 'ocr') return '报告项目识别 · 可修改'
  return '按指标归类 · 可修改'
}
