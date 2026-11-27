<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { Heart, ShieldCheck, RefreshCw, ChevronRight, Smartphone, X, Watch, Scale, CircleHelp, Unplug } from 'lucide-vue-next'
import { isAndroidHost, hasHealthBridge, healthMetrics, nativeHealth, type HealthCode, type HealthConnection } from '../apple-health'

const props = defineProps<{ memberId: number; memberName: string; canRead: boolean; request: (path: string, options?: RequestInit) => Promise<any> }>()
const granted = ref<HealthCode[] | undefined>()
const data = ref<HealthConnection | null>(null)
const loading = ref(true)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const available = ref(false)
const editor = ref<'consent' | 'help' | 'disconnect' | 'metric' | ''>('')
const dialog = ref<HTMLDialogElement>()
const accepted = ref(false)
const selected = ref<HealthCode[]>(['steps', 'activeEnergy', 'exerciseTime'])
const selectedMetric = ref<HealthCode>('steps')
const serverHost = window.location.host
const metric = computed(() => healthMetrics.find(m => m.code === selectedMetric.value)!)
const localToday = () => new Date().toLocaleDateString('sv-SE')
const today = computed(() => data.value?.window_end || localToday())
const android = isAndroidHost()
const platform = android ? 'Health Connect' : 'Apple 健康'
const device = android ? '安卓' : 'iPhone'
const path = `/members/${props.memberId}/${android ? 'android' : 'apple'}-health`
let alive = true
let loadVersion = 0
function value(code: HealthCode, day = today.value) {
  if (android && granted.value && !granted.value.includes(code)) return undefined
  return data.value?.records.find(r => r.code === code && r.day === day)?.value }
function format(value: number | undefined) { return value === undefined ? '—' : value.toLocaleString('zh-CN', { maximumFractionDigits: 1 }) }
const synced = computed(() => data.value?.last_synced_at ? new Date(data.value.last_synced_at).toLocaleString('zh-CN', { hour12: false }) : '')
const chartDays = computed(() => {
  const end = new Date(today.value + 'T12:00:00')
  return Array.from({ length: 7 }, (_, i) => { const d = new Date(end); d.setDate(d.getDate() - 6 + i); return d.toLocaleDateString('sv-SE') })
})
const chartMaximum = computed(() => Math.max(1, ...chartDays.value.map(day => value(selectedMetric.value, day) ?? 0)))
async function load() {
  error.value = ''
  const version = ++loadVersion
  if (!props.canRead) { data.value = null; loading.value = false; return }
  try {
    const result = await props.request(path)
    if (alive && version === loadVersion) data.value = result
  } catch (e) {
    if (alive && version === loadVersion) { data.value = null; error.value = (e as Error).message }
  } finally { if (alive && version === loadVersion) loading.value = false }
}
async function run(task: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = ''; notice.value = ''
  try { await task() } catch (e) { if (alive) error.value = (e as Error).message }
  finally { if (alive) busy.value = false }
}
function openConsent() {
  if (!available.value || !data.value?.can_connect || busy.value) return
  selected.value = data.value.active ? [...data.value.scopes] : ['steps', 'activeEnergy', 'exerciseTime']
  accepted.value = false; editor.value = 'consent'; error.value = ''
}
async function upload() {
  const connection = data.value
  if (!alive || !connection?.active || !connection.consent_id) return
  const result = await nativeHealth('read', connection.scopes)
  if (!alive) return
  const { granted_scopes, ...snapshot } = result
  if (android) {
    granted.value = granted_scopes
    if (granted_scopes && !granted_scopes.length) throw new Error('Health Connect 读取权限未开启，请通过「连接设备」授权。')
  }
  const updated = await props.request(path + '/sync', { method: 'POST', body: JSON.stringify({ ...snapshot, consent_id: connection.consent_id }) })
  if (!alive) return
  data.value = updated
  notice.value = result.records.length ? '已更新最近 7 天可读取的健康数据。' : '暂无同步记录。'
}
async function connect() {
  if (!accepted.value || !selected.value.length || !available.value) return
  await run(async () => {
    const scopes = [...selected.value]
    // Completion means the system request finished, not that read access was granted.
    const reply = await nativeHealth('authorize', scopes)
    if (!alive) return
    if (android && reply.granted_scopes) {
      granted.value = reply.granted_scopes
      if (!granted.value.length) throw new Error('未授予 Health Connect 读取权限，请选择要允许读取的项目。')
    }
    const result = await props.request(path, { method: 'PUT', body: JSON.stringify({ scopes, consent: true, is_self: true, policy_version: android ? '2026-11-17' : '2026-11-16' }) })
    if (!alive) return
    data.value = result; editor.value = ''
    await upload()
  })
}
async function disconnect() {
  await run(async () => {
    await props.request(path, { method: 'DELETE' })
    if (!alive) return
    editor.value = ''; await load()
    notice.value = '已停止同步并删除本系统中的设备摘要。'
  })
}
function detail(code: HealthCode) { selectedMetric.value = code; editor.value = 'metric' }
async function refreshAvailability() {
  if (!hasHealthBridge()) return
  try {
    const reply = await nativeHealth('availability')
    if (!alive) return
    available.value = reply.available === true
    if (android) granted.value = reply.granted_scopes
  } catch { if (alive) available.value = false }
}
function focusRefresh() {
  if (!busy.value && props.canRead) { void load(); void refreshAvailability() }
}
const activeMetrics = computed(() => healthMetrics.filter(item => data.value?.scopes.includes(item.code)))
const needsPermission = computed(() => android && !!granted.value && !activeMetrics.value.some(item => granted.value!.includes(item.code)))
watch(editor, async (value) => { await nextTick(); if (value && !dialog.value?.open) dialog.value?.showModal(); else if (!value) dialog.value?.close() })
watch(() => props.canRead, () => { data.value = null; editor.value = ''; void load() })
onMounted(() => {
  focusRefresh()
  window.addEventListener('focus', focusRefresh)
})
onUnmounted(() => { alive = false; loadVersion++; window.removeEventListener('focus', focusRefresh) })
</script>

<template>
  <section v-if="canRead" class="health-hub">
    <p v-if="loading" class="empty" role="status">正在读取健康数据…</p>
    <p v-if="error" class="message error" role="alert">{{ error }}<button class="text-link" :disabled="busy" @click="load">重新加载</button></p>
    <p v-if="notice" class="message success" role="status">{{ notice }}</p>
    <template v-if="!loading && data">
        <div class="health-section-heading"><div><h2>健康设备</h2></div><ShieldCheck :size="23" /></div>
        <section class="health-source-card">
          <div class="health-source-main"><div><h3>{{ platform }}</h3><p class="health-connection-state" :class="{ connected: data.active }"><i></i>{{ data.active && !needsPermission ? '已开启同步许可' : '尚未连接' }}<span>{{ device }}</span></p><small>{{ synced ? '数据更新于 ' + synced : '连接后，查看最近 7 天的健康摘要' }}</small></div><span class="apple-health-icon large"><Heart :size="38" fill="currentColor" /></span></div>
          <div v-if="data.active" class="health-scope-tags"><span v-for="item in healthMetrics.filter(m => data!.scopes.includes(m.code))" :key="item.code">{{ item.name }}</span></div>
          <div class="health-source-actions"><button @click="editor = 'help'"><CircleHelp :size="16" />常见问题</button><button :disabled="busy || !available || !data.can_connect" @click="openConsent">{{ data.active && !needsPermission ? '管理同步范围' : '连接设备' }}<ChevronRight :size="16" /></button></div>
        </section>
        <div v-if="!available" class="health-platform-note"><Smartphone :size="22" /><div><b>请在 {{ device }} App 中连接</b><p>当前环境无法读取 {{ platform }}。请使用支持健康数据的家和 {{ device }} App，在系统授权后同步。</p></div></div>
        <p v-if="!data.can_connect" class="health-platform-note">当前为家人档案。请切换到由你的账号管理、关系为“本人”的档案，连接自己的 {{ device }} 健康。</p>
        <div v-if="data.active" class="health-sync-actions"><button class="primary wide" :disabled="busy || !available || !data.can_connect || needsPermission" @click="run(upload)"><RefreshCw :size="17" :class="{ spinning: busy }" />{{ busy ? '正在处理…' : '立即同步' }}</button><button class="health-disconnect" :disabled="busy" @click="editor = 'disconnect'"><Unplug :size="16" />停止同步与删除数据</button></div>
      <section v-if="data.active" class="health-device-data">
        <div class="health-group-heading"><h2>最近同步数据</h2><span v-if="data.window_end">{{ data.window_end }}</span></div>
        <p v-if="needsPermission" class="health-panel health-state">系统读取权限未开启，请连接设备并完成授权。</p>
        <template v-else>
          <p v-if="!activeMetrics.some(item => chartDays.some(day => value(item.code, day) !== undefined))" class="health-panel health-state">暂无同步记录</p>
          <div v-else class="health-card-grid">
            <button v-for="item in activeMetrics" :key="item.code" class="health-metric-card" :style="{ '--metric': item.color }" @click="detail(item.code)">
              <span class="health-metric-label"><b>{{ item.name }}</b><ChevronRight :size="15" /></span>
              <span v-if="value(item.code) !== undefined" class="health-metric-number"><strong>{{ format(value(item.code)) }}</strong><small>{{ item.unit }}</small></span>
              <span v-else class="health-metric-empty">{{ granted && !granted.includes(item.code) ? '未授权读取' : '当天暂无记录' }}</span>
            </button>
          </div>
        </template>
      </section>
        <section class="health-privacy-card"><ShieldCheck :size="22" /><div><h3>同步与隐私</h3><p>只读取你选择且系统允许的数据，不向 {{ platform }}写入。确认后，最近 7 天摘要会保存到当前系统，供本人账号查看，不随家人查看权限共享，也不发送给小康模型。</p><small>“完成授权流程”不代表所有项目已获准读取；无数据或未允许读取的项目均显示为空。</small></div></section>
        <section class="health-hardware"><h3>更多健康记录方式</h3><div><article><Scale :size="29" /><b>体脂秤</b><small>经 {{ platform }}间接同步体重</small></article><article><Watch :size="29" /><b>手环手表</b><small>支持写入 {{ platform }}的设备</small></article></div><p>请先在设备配套 App 中开启 {{ platform }}共享，再在这里授权与同步。当前暂不支持直接配对蓝牙设备。</p></section>
    </template>
    <dialog ref="dialog" class="health-dialog" @cancel.prevent="!busy && (editor = '')" @click="event => { if (event.target === dialog && !busy) editor = '' }">
      <header><h2>{{ { '': '', consent: `连接 ${platform}`, help: `关于 ${platform}`, disconnect: '停止同步', metric: metric.name }[editor] }}</h2><button class="icon-btn" aria-label="关闭对话框" :disabled="busy" @click="editor = ''"><X :size="21" /></button></header>
      <p v-if="error" class="message error" role="alert">{{ error }}</p>
      <form v-if="editor === 'consent'" @submit.prevent="connect">
        <p>选择希望同步的数据。下一步将在 {{ device }} 系统中请求读取权限，你可以逐项决定。</p>
        <div class="health-consent-list"><label v-for="item in healthMetrics" :key="item.code"><input v-model="selected" type="checkbox" :value="item.code" :disabled="busy"><span><b>{{ item.name }}</b><small>{{ item.description }}</small></span><small>{{ item.unit }}</small></label></div>
        <div class="health-consent-summary"><b>将保存至：{{ memberName }}的本人档案</b><p>接收服务器：{{ serverHost }}。同步最近 7 天摘要到当前系统，仅本人账号查看；不会用于模型问答。停止同步时可删除本系统摘要，{{ platform }}中的原始记录不受影响。</p></div>
        <label class="health-consent-check"><input v-model="accepted" type="checkbox" :disabled="busy"><span>我确认这是我本人的档案，并同意读取所选健康数据、将摘要保存至当前系统。</span></label>
        <button class="primary wide" :disabled="busy || !accepted || !selected.length">{{ busy ? '正在请求授权与同步…' : '同意并继续系统授权' }}</button><button type="button" class="health-cancel" :disabled="busy" @click="editor = ''">暂不连接</button>
      </form>
      <div v-else-if="editor === 'help' && android" class="health-faq"><h3>如何连接 Health Connect？</h3><p>在 Android App 中选择项目并允许系统读取。在系统设置的 Health Connect 中可以调整读取权限。</p><h3>为什么没有数据？</h3><p>请确认设备应用已将记录写入 Health Connect，然后返回这里立即同步。</p></div>
      <div v-else-if="editor === 'help'" class="health-faq"><h3>为什么浏览器不能读取？</h3><p>{{ platform }}通过 {{ device }} App 的 HealthKit 提供数据，Safari 和普通网页没有这一读取入口。</p><h3>授权后还是没有数据？</h3><p>请确认「健康」中已有对应记录，并在「健康 → 个人头像 → App 和服务 → 家和」中检查读取权限。心率、睡眠等通常需要手表或其他设备记录。系统不会向 App 披露某项读取权限是否被拒绝。</p><h3>如何撤销？</h3><p>点击「停止同步与删除数据」可删除当前系统摘要。再到 {{ device }}「健康」的 App 和服务中关闭家和的读取权限。</p><h3>数据如何统计？</h3><p>步数、活动能量与运动时长按设备当地日期累计；心率和体重取当天最近一条；睡眠为当天零点至次日零点的实际睡眠时长，重叠时段去重。没有记录时不填入 0。</p></div>
      <div v-else-if="editor === 'disconnect'"><p>停止向当前档案同步，并删除本系统保存的全部 {{ platform }}摘要。你可以稍后重新连接。</p><p>{{ device }}「健康」中的原始记录会保留。系统读取权限可在 {{ platform }} 的系统设置中关闭。</p><button class="primary wide" :disabled="busy" @click="disconnect">{{ busy ? '正在删除…' : '停止同步并删除摘要' }}</button></div>
      <div v-else-if="editor === 'metric'" class="health-metric-detail"><p>{{ metric.description }} · {{ data?.timezone || '设备当地时间' }}</p><div class="health-detail-bars" :style="{ '--metric-color': metric.color }"><div v-for="day in chartDays" :key="day"><b>{{ format(value(selectedMetric, day)) }}</b><span :class="{ missing: value(selectedMetric, day) === undefined }" :style="{ height: Math.max(3, (value(selectedMetric, day) ?? 0) / chartMaximum * 95) + 'px' }"></span><small>{{ day.slice(5).replace('-', '/') }}</small></div></div><p>单位：{{ metric.unit }}。— 表示暂无可读取记录。</p><small>{{ synced ? '上次同步：' + synced : `连接 ${platform}后可查看实际数据。` }}</small></div>
    </dialog>
  </section>
</template>
