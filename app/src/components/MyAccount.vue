<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { FolderHeart, Users, CalendarCheck, Settings, ChevronRight, FileText, Activity, ShieldCheck, LogOut, Plus, UserRound, Heart, Pencil, Network } from 'lucide-vue-next'
import type { MedicalReport } from './MedicalFolder.vue'
import { reportTitle } from '../report-labels'
import VisitExport from './VisitExport.vue'
type Member = { id: number; name: string; relation: string; birthday: string; note: string; scopes: string[] }
const props = defineProps<{ page: string; user: { name: string; username: string }; member: Member; members: Member[]; reports: MedicalReport[]; busy: boolean; request: (path: string, options?: RequestInit) => Promise<any> }>()
const emit = defineEmits<{ navigate: [page: string]; edit: []; upload: []; logout: [] }>()
const status = ref('正在读取…')
const canRead = computed(() => props.member.scopes.includes('read'))
const sortedReports = computed(() => [...props.reports].sort((a, b) => (b.report_date || '').localeCompare(a.report_date || '') || b.id - a.id).slice(0, 3))
onMounted(async () => {
  try { const result = await props.request('/assistant/status'); status.value = result.configured ? result.model + ' · 已配置' : '本地档案问答' }
  catch { status.value = '暂时无法读取连接状态' }
})
</script>

<template>
  <section v-if="page === '我的'" class="my-account">
    <section class="my-card my-identity"><span class="profile-avatar"><UserRound :size="27" /></span><div><h2>{{ user.name }}</h2><p>{{ user.username }} · {{ members.length }} 位家庭成员</p></div></section>
    <section class="my-card"><header><h2>健康服务</h2><button class="text-link" @click="emit('navigate', '健康总览')">总览<ChevronRight :size="16" /></button></header><div class="my-shortcuts"><button @click="emit('navigate', '病历夹')"><FileText :size="24" /><span>报告</span></button><button @click="emit('navigate', '慢病跟踪')"><Activity :size="24" /><span>趋势</span></button><button @click="emit('navigate', '生活计划')"><CalendarCheck :size="24" /><span>计划</span></button></div></section>
    <section class="my-card my-menu">
      <button @click="emit('navigate', '健康档案')"><FolderHeart :size="25" /><span>健康档案</span><ChevronRight :size="21" /></button>
      <button @click="emit('navigate', '家庭成员')"><Users :size="25" /><span>我的家人</span><ChevronRight :size="21" /></button>
      <button @click="emit('navigate', '家庭对照')"><Network :size="25" /><span>家庭对照</span><ChevronRight :size="21" /></button>
      <button @click="emit('navigate', '生活计划')"><CalendarCheck :size="25" /><span>健康行动</span><ChevronRight :size="21" /></button>
    </section>
    <section class="my-card my-menu"><button @click="emit('navigate', '设置')"><Settings :size="25" /><span>设置</span><ChevronRight :size="21" /></button></section>
    <p class="my-brand"><Heart :size="20" />小康 · 家庭健康助手</p>
  </section>
  <section v-else-if="page === '健康档案'" class="health-archive">
    <div class="archive-heading"><h2>健康资料</h2><button v-if="member.scopes.includes('manage')" class="text-link" @click="emit('edit')">编辑资料<Pencil :size="15" /></button></div>
    <div class="archive-basics"><article class="my-card"><UserRound :size="26" /><h3>基础信息</h3><dl><dt>姓名</dt><dd>{{ member.name }}</dd><dt>关系</dt><dd>{{ member.relation }}</dd><dt>出生日期</dt><dd>{{ member.birthday }}</dd></dl></article><article class="my-card"><Heart :size="26" /><h3>档案备注</h3><p>{{ member.note || '暂无备注，可在编辑资料中补充。' }}</p></article></div>
    <nav class="archive-tabs" aria-label="档案分类"><button class="selected" @click="emit('navigate', '病历夹')">病历夹</button><button @click="emit('navigate', '健康记忆')">健康记忆</button><button @click="emit('navigate', '健康记录')">健康记录</button><button @click="emit('navigate', '慢病跟踪')">趋势</button></nav>
    <div class="archive-heading"><h2>病历夹</h2><button v-if="canRead" class="text-link" @click="emit('navigate', '病历夹')">全部 {{ reports.length }} 份<ChevronRight :size="16" /></button></div>
    <template v-if="canRead"><button v-for="report in sortedReports" :key="report.id" class="my-card archive-report" @click="emit('navigate', '病历夹')"><header><b>报告单</b><small>{{ report.report_date ? '报告日期 ' + report.report_date : '日期待确认' }}</small></header><div><img v-if="report.mime.startsWith('image/')" :src="`/api/v1/members/${member.id}/reports/${report.id}/thumbnail`" :alt="report.name" loading="lazy"><FileText v-else :size="30" /><span><b :title="reportTitle(report)">{{ reportTitle(report) }}</b><small class="archive-file-name" :title="report.name">{{ report.name }}</small><small>{{ ['queued', 'processing', 'analyzing'].includes(report.ocr_status) ? '正在识别与解读' : report.ocr_status === 'failed' ? '识别未完成' : '已归档' }}</small></span><ChevronRight :size="19" /></div></button><section v-if="!reports.length" class="my-card archive-empty"><h3>暂无就医资料</h3><p>报告原图将上传至云端识别，结果会按报告日期归档。</p><button v-if="member.scopes.includes('write')" class="secondary" @click="emit('upload')"><Plus :size="18" />上传报告</button></section></template>
    <p v-else class="my-card">当前账号尚未获得这位成员的健康资料查看权限。</p>
    <VisitExport v-if="member.scopes.includes('export')" :key="member.id" :member-id="member.id" :name="member.name" />
    <button class="my-card archive-action" @click="emit('navigate', '生活计划')"><CalendarCheck :size="24" /><span><b>健康行动</b><small>查看日常计划与打卡</small></span><ChevronRight :size="20" /></button>
  </section>
  <section v-else class="my-account">
    <section class="my-card settings-card"><h2>账号信息</h2><dl><dt>名称</dt><dd>{{ user.name }}</dd><dt>账号</dt><dd>{{ user.username }}</dd></dl></section>
    <section class="my-card settings-card"><h2>小康助手</h2><dl><dt>模型服务</dt><dd>{{ status }}</dd><dt>聊天记录</dt><dd>按账号、成员及对话分别保存</dd></dl></section>
    <button v-if="member.scopes.includes('manage')" class="my-card archive-action" @click="emit('navigate', 'RAG 检索调试')"><Activity :size="22" /><span><b>RAG 检索调试</b><small>查看召回、过滤与模型上下文</small></span><ChevronRight :size="19" /></button>
    <section class="my-card settings-card"><h2><ShieldCheck :size="20" />资料与权限</h2><p>报告原件与聊天记录保存在本机。生成 AI 解读时，会将报告文字和指标发送给已配置的模型服务。</p><button class="text-link" @click="emit('navigate', '家庭成员')">管理家人与访问授权<ChevronRight :size="17" /></button></section>
    <button class="my-card logout-button" :disabled="busy" @click="emit('logout')"><LogOut :size="21" />退出登录</button>
  </section>
</template>
