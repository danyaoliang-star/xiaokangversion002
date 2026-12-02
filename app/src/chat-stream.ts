export const chatStreamType = 'application/x-ndjson'
export type ReportStage = 'generating_report' | 'checking_report'

type ChatEvent<T> =
  | { type: 'start' | 'heartbeat' }
  | { type: 'delta'; text: string }
  | { type: 'stage'; stage: ReportStage }
  | { type: 'error'; message: string }
  | { type: 'complete'; messages: T[] }

export async function readChatReply<T>(response: Response, onDelta: (text: string) => void,
  onActivity: () => void, onStage: (stage: ReportStage) => void): Promise<T[]> {
  if (!response.headers.get('Content-Type')?.includes(chatStreamType)) {
    const result = await response.json()
    if (Array.isArray(result.messages)) return result.messages
    throw new Error('未收到有效回答，请重试。')
  }
  const reader = response.body?.getReader()
  if (!reader) throw new Error('当前页面无法读取流式回答，请重试。')
  const decoder = new TextDecoder()
  let pending = ''
  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) throw new Error('连接中断，回答未完成。')
      onActivity()
      pending += decoder.decode(value, { stream: true })
      const lines = pending.split('\n')
      pending = lines.pop() || ''
      for (const line of lines) {
        if (!line.trim()) continue
        const event: ChatEvent<T> = JSON.parse(line)
        if (event.type === 'delta') onDelta(event.text)
        else if (event.type === 'stage') onStage(event.stage)
        else if (event.type === 'error') throw new Error(event.message)
        else if (event.type === 'complete') {
          if (Array.isArray(event.messages)) return event.messages
          throw new Error('未收到有效回答，请重试。')
        }
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}

export function createReplyReveal(render: (text: string) => void) {
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  let target = ''
  let visible = ''
  let timer: number | undefined
  let complete: (() => void) | undefined

  function stop() {
    clearTimeout(timer)
    timer = undefined
    complete?.()
    complete = undefined
  }
  function showAll() {
    visible = target
    render(visible)
    stop()
  }
  function reveal() {
    if (timer !== undefined) return
    if (reduceMotion || visible.length >= target.length) {
      showAll()
      return
    }
    const remaining = target.length - visible.length
    let end = Math.min(target.length, visible.length + Math.max(5, Math.ceil(remaining / 20)))
    const last = target.charCodeAt(end - 1)
    if (last >= 0xd800 && last <= 0xdbff && end < target.length) end++
    visible = target.slice(0, end)
    render(visible)
    if (visible.length === target.length) stop()
    else timer = window.setTimeout(() => { timer = undefined; reveal() }, 26)
  }

  return {
    append(text: string) { target += text; reveal() },
    finish(text: string) {
      target = text
      if (!text.startsWith(visible)) visible = ''
      return new Promise<void>(resolve => { complete = resolve; reveal() })
    },
    showAll,
    stop,
  }
}
