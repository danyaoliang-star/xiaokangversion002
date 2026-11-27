<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { Brain, Plus, Search, Pencil, Archive, RotateCcw, Trash2, ShieldCheck, Check, X } from 'lucide-vue-next'

type Memory = { id: number; category: string; content: string; state: string; valid_until: string | null; expired: boolean; revision: number; updated_at: string; source_message_id: number | null; use_in_model: boolean; model_destination: string | null }
const props = defineProps<{ memberId: number; memberName: string; canRead: boolean; request: (path: string, options?: RequestInit) => Promise<any> }>()
const rows = ref<Memory[]>([])
const categories = ref<Record<string, string>>({})
const canWrite = ref(false)
const loading = ref(true)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const search = ref('')
const filter = ref('active')
const category = ref('')
const editing = ref(false)
const editorElement = ref<HTMLFormElement>()
const editId = ref<number | null>(null)
const revision = ref(0)
const destination = ref<string | null>(null)
const form = ref({ category: 'other', content: '', state: 'active', valid_until: '', use_in_model: false, confirmed: false })
let alive = true
let poll: ReturnType<typeof setInterval> | undefined
const activeCount = computed(() => rows.value.filter(row => row.state === 'active' && !row.expired).length)
const visible = computed(() => rows.value.filter(row => (filter.value === 'all' ? row.state !== 'deleted' : filter.value === 'active' ? row.state === 'active' && !row.expired : filter.value === 'inactive' ? row.state === 'archived' || row.state === 'active' && row.expired : row.state === 'deleted') && (!category.value || row.category === category.value) && row.content.toLowerCase().includes(search.value.toLowerCase().trim())))
function stateText(row: Memory) { return row.state === 'deleted' ? '回收站' : row.state === 'archived' ? '已停用' : row.expired ? '已过期' : '生效中' }
function dateText(value: string) { return new Date(value).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false }) }
async function load() {
  try {
    const result = await props.request(`/members/${props.memberId}/memories`)
    if (!alive) return
    rows.value = result.items; categories.value = result.categories; canWrite.value = result.can_write
    if (!canWrite.value) editing.value = false
  } catch (e) {
    if (!alive) return
    rows.value = []; canWrite.value = false; editing.value = false; error.value = (e as Error).message
  } finally { if (alive) loading.value = false }
}
function edit(row?: Memory) {
  editId.value = row?.id ?? null; revision.value = row?.revision || 0
  form.value = { category: row?.category || 'other', content: row?.content || '', state: row?.state || 'active', valid_until: row?.valid_until || '', use_in_model: !!(row?.use_in_model && row.model_destination === destination.value), confirmed: false }
  editing.value = true; error.value = ''; notice.value = ''
  nextTick(() => editorElement.value?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
}
async function save() {
  if (busy.value || !form.value.confirmed || !form.value.content.trim()) return
  busy.value = true; error.value = ''; notice.value = ''
  try {
    const body = { ...form.value, valid_until: form.value.valid_until || null, model_destination: form.value.use_in_model ? destination.value : null, revision: revision.value, confirmed: true }
    const result = await props.request(`/members/${props.memberId}/memories${editId.value ? '/' + editId.value : ''}`, { method: editId.value ? 'PUT' : 'POST', body: JSON.stringify(body) })
    if (!alive) return
    editing.value = false; notice.value = result.duplicate ? '相同信息已存在，未重复保存。' : '已保存健康记忆。'
    filter.value = 'all'; search.value = ''; category.value = ''; await load()
  } catch (e) { if (alive) error.value = (e as Error).message }
  finally { if (alive) busy.value = false }
}
async function changeState(row: Memory, state: string) {
  if (busy.value) return
  busy.value = true; error.value = ''; notice.value = ''
  try {
    await props.request(`/members/${props.memberId}/memories/${row.id}`, { method: 'PUT', body: JSON.stringify({ category: row.category, content: row.content, valid_until: row.valid_until, state, revision: row.revision, confirmed: true, use_in_model: state !== 'deleted' && row.use_in_model && row.model_destination === destination.value, model_destination: row.model_destination }) })
    if (!alive) return
    notice.value = state === 'deleted' ? '已移入回收站，不再作为健康记忆使用；历史对话仍保留。' : state === 'active' ? '已恢复。过期条目需修改有效期后才生效。' : '已停用，不再作为健康记忆使用。'
    await load()
  } catch (e) { if (alive) error.value = (e as Error).message; await load() }
  finally { if (alive) busy.value = false }
}
async function refresh() { if (!busy.value) await load() }
onMounted(async () => {
  await load()
  try { const status = await props.request('/assistant/status'); if (alive) destination.value = status.memory_destination } catch { /* Local memory remains available. */ }
  if (alive) { poll = setInterval(refresh, 15000); window.addEventListener('focus', refresh) }
})
onUnmounted(() => { alive = false; clearInterval(poll); window.removeEventListener('focus', refresh) })
</script>

<template>
  <section class="health-memories">
    <header class="memory-intro"><span><Brain :size="27" /></span><div><h1>{{ memberName }}的健康记忆</h1><p>明确记下的事，下次也记得</p></div><button v-if="canWrite" class="memory-add" :disabled="busy" aria-label="添加健康记忆" @click="edit()"><Plus :size="22" /></button></header>
    <p class="memory-privacy"><ShieldCheck :size="17" /><span>由用户确认保存，按成员独立管理。拥有该成员资料查看权限的账号可查看；生效中的记忆可跨对话查阅。</span></p>
    <p v-if="error" class="error" role="alert">{{ error }}</p><p v-if="notice" class="memory-notice" role="status">{{ notice }}</p>
    <form v-if="editing && canWrite" ref="editorElement" class="memory-card memory-editor" @submit.prevent="save">
      <header><h2>{{ editId ? '编辑记忆' : '添加健康记忆' }}</h2><button class="icon-btn" type="button" aria-label="取消编辑记忆" @click="editing = false"><X :size="19" /></button></header>
      <p>正在保存到 <b>{{ memberName }}</b> 的档案。记录用户陈述，不能替代医生诊断或处方。</p>
      <label>分类<select v-model="form.category"><option v-for="(label, key) in categories" :key="key" :value="key">{{ label }}</option></select></label>
      <label>要记住的信息<textarea v-model="form.content" aria-label="要记住的信息" rows="4" maxlength="500" required placeholder="例如：用户自述乳糖不耐受"></textarea><small>{{ form.content.length }}/500</small></label>
      <label>有效至（可选）<input v-model="form.valid_until" aria-label="记忆有效期" type="date"><small>留空表示长期保留；过期后不参与记忆问答。</small></label>
      <label v-if="destination" class="memory-check"><input v-model="form.use_in_model" type="checkbox"><span>允许这条记忆用于当前模型的后续问答<small>将发送到 {{ destination }}。仅此条生效记忆适用，切换模型服务后需重新确认。</small></span></label>
      <p v-else class="memory-editor-note">当前未配置模型，这条记忆仅在本地保存和查阅。</p>
      <label class="memory-check"><input v-model="form.confirmed" type="checkbox" required><span>已核对成员和内容，确认保存。</span></label>
      <button class="primary wide" :disabled="busy || !form.confirmed || !form.content.trim()"><Check :size="16" />{{ busy ? '保存中…' : '保存记忆' }}</button>
    </form>
    <div class="memory-summary"><strong>{{ activeCount }}</strong><span>条生效记忆</span><small>在小康中问“你记住了什么”即可查阅</small></div>
    <nav class="memory-tabs" aria-label="记忆状态"><button v-for="tab in [{ key: 'active', label: '生效中' }, { key: 'inactive', label: '停用 / 过期' }, { key: 'all', label: '全部' }, { key: 'deleted', label: '回收站' }]" :key="tab.key" :class="{ selected: filter === tab.key }" @click="filter = tab.key">{{ tab.label }}</button></nav>
    <div class="memory-search"><label><Search :size="17" /><input v-model="search" aria-label="搜索健康记忆" placeholder="搜索记住的内容"></label><select v-model="category" aria-label="筛选记忆分类"><option value="">全部分类</option><option v-for="(label, key) in categories" :key="key" :value="key">{{ label }}</option></select></div>
    <p v-if="loading" class="memory-empty">正在读取记忆…</p>
    <article v-for="row in visible" :key="row.id" class="memory-card memory-item"><header><span class="memory-category">{{ categories[row.category] }}</span><small :class="{ inactive: row.state !== 'active' || row.expired }">{{ stateText(row) }}</small></header><p>{{ row.content }}</p><small class="memory-origin">{{ row.source_message_id ? '来自用户对话，已确认保存' : '用户手动保存' }} · #{{ row.id }}</small><time :datetime="row.updated_at">更新于 {{ dateText(row.updated_at) }}</time><small v-if="row.valid_until">有效至 {{ row.valid_until }}</small><small class="memory-model">{{ row.state !== 'active' || row.expired ? '当前不参与问答' : row.use_in_model && row.model_destination === destination ? '已允许用于当前模型问答' : row.use_in_model ? '模型服务已变化，当前仅在本地使用' : '仅本地记忆问答' }}</small><footer v-if="canWrite"><template v-if="row.state !== 'deleted'"><button :disabled="busy" @click="edit(row)"><Pencil :size="15" />编辑</button><button :disabled="busy" @click="changeState(row, row.state === 'archived' ? 'active' : 'archived')"><Archive v-if="row.state === 'active'" :size="15" /><RotateCcw v-else :size="15" />{{ row.state === 'active' ? '停用' : '启用' }}</button><button :disabled="busy" @click="changeState(row, 'deleted')"><Trash2 :size="15" />移入回收站</button></template><button v-else :disabled="busy" @click="changeState(row, 'archived')"><RotateCcw :size="15" />恢复为停用</button></footer></article>
    <div v-if="!loading && !visible.length" class="memory-card memory-empty"><Brain :size="32" /><h2>{{ filter === 'deleted' ? '回收站是空的' : '还没有符合条件的记忆' }}</h2><p>{{ search || category ? '试试其他关键词或分类。' : '可以在小康里说“帮我记住：……”并确认保存，也可以在这里手动添加。' }}</p><button v-if="canWrite && filter !== 'deleted'" class="secondary" @click="edit()"><Plus :size="16" />添加一条记忆</button></div>
    <p class="memory-footnote">健康记忆来自用户提供的信息，不自动从报告推断疾病或药物过敏。停用、过期和回收站条目不参与新的记忆问答；历史对话会继续保留。</p>
  </section>
</template>
