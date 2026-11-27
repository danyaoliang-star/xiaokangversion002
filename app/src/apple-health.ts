export const healthMetrics = [
  { code: 'steps', name: '步数', unit: '步', color: '#f39a57', description: '每天累计步数' },
  { code: 'activeEnergy', name: '活动能量', unit: '千卡', color: '#ef7093', description: '每天累计活动能量' },
  { code: 'exerciseTime', name: '运动时长', unit: '分钟', color: '#3ebba0', description: '每天累计运动时间' },
  { code: 'sleep', name: '睡眠', unit: '小时', color: '#8a7bdc', description: '每天实际睡眠时长，重叠时段去重' },
  { code: 'heartRate', name: '心率', unit: '次/分', color: '#ef7890', description: '当天最近一次测量' },
  { code: 'bodyMass', name: '体重', unit: 'kg', color: '#6d9ce6', description: '当天最近一次测量' },
] as const
export type HealthCode = typeof healthMetrics[number]['code']
export type HealthRecord = { code: HealthCode; day: string; value: number }
export type HealthConnection = {
  can_connect: boolean; active: boolean; scopes: HealthCode[]; consent_id: string | null;
  last_synced_at: string | null; timezone: string; window_end: string | null; records: HealthRecord[]
}
type NativeReply = { available?: boolean; granted_scopes?: HealthCode[]; window_start: string; window_end: string; timezone: string; records: HealthRecord[] }
declare global {
  interface Window {
    webkit?: { messageHandlers?: { appleHealth?: { postMessage: (message: unknown) => Promise<NativeReply> } } }
  }
}
export const isAndroidHost = () => typeof window.JiaheAndroid?.health === 'function'
export const hasHealthBridge = () => isAndroidHost() || typeof window.webkit?.messageHandlers?.appleHealth?.postMessage === 'function'
export async function nativeHealth(action: 'availability' | 'authorize' | 'read', scopes: HealthCode[] = []): Promise<NativeReply> {
  if (isAndroidHost()) {
    const id = Date.now().toString(36) + Math.random().toString(36).slice(2)
    return new Promise<NativeReply>((resolve, reject) => {
      const receive = (event: Event) => {
        const detail = (event as CustomEvent).detail
        if (detail.id !== id) return
        clearTimeout(timer); window.removeEventListener('jiahe-health', receive)
        if (detail.result.error) reject(new Error(detail.result.error))
        else resolve(detail.result)
      }
      const timer = setTimeout(() => { window.removeEventListener('jiahe-health', receive); reject(new Error('健康读取超时，请重试')) }, 180000)
      window.addEventListener('jiahe-health', receive)
      window.JiaheAndroid!.health(action, JSON.stringify(scopes), id)
    })
  }
  const handler = window.webkit?.messageHandlers?.appleHealth
  if (!handler) throw new Error('请在家和 iPhone App 中连接 Apple 健康，浏览器无法读取健康数据。')
  let timeout: ReturnType<typeof setTimeout> | undefined
  try {
    return await Promise.race([
      handler.postMessage({ action, scopes }),
      new Promise<never>((_, reject) => { timeout = setTimeout(() => reject(new Error('健康数据读取超时，请返回 App 重试。')), 180000) }),
    ])
  } finally { clearTimeout(timeout) }
}
