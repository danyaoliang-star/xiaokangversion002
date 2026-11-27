<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from 'vue'
import { Pencil, Plus } from 'lucide-vue-next'
import MemberAvatar from './MemberAvatar.vue'
type SwitchMember = { id: number; name: string; relation: string; scopes: string[] }
const props = defineProps<{ members: SwitchMember[]; selectedId: number; disabled?: boolean; label?: string; addLabel?: string }>()
const emit = defineEmits<{ select: [id: number]; add: []; edit: [] }>()
const scroller = ref<HTMLElement>()
async function revealSelected() {
  await nextTick()
  const container = scroller.value
  const selected = container?.querySelector<HTMLElement>('[data-selected="true"]')
  if (!container || !selected) return
  const bounds = selected.getBoundingClientRect()
  const viewport = container.getBoundingClientRect()
  if (bounds.left < viewport.left) container.scrollBy({ left: bounds.left - viewport.left - 3 })
  else if (bounds.right > viewport.right) container.scrollBy({ left: bounds.right - viewport.right + 3 })
}
watch(() => [props.selectedId, props.members.length], revealSelected)
onMounted(revealSelected)
</script>
<template>
  <div class="member-switcher" role="group" :aria-label="label || '切换家庭成员'">
    <div ref="scroller" class="member-switcher-list">
      <div v-for="member in members" :key="member.id" class="member-pill" :class="{ selected: member.id === selectedId }" :data-selected="member.id === selectedId">
        <button class="member-pill-select" :aria-label="'切换到' + member.name" :aria-pressed="member.id === selectedId" :disabled="disabled" :title="member.name + ' · ' + member.relation" @click="emit('select', member.id)">
          <MemberAvatar :member-id="member.id" :relation="member.relation" /><span>{{ member.name }}</span>
        </button>
        <button v-if="member.id === selectedId && member.scopes.includes('manage')" class="member-pill-edit" :aria-label="'编辑' + member.name + '的资料'" :disabled="disabled" @click="emit('edit')"><Pencil :size="17" /></button>
      </div>
    </div>
    <button class="member-switcher-add" aria-label="添加家庭成员" :disabled="disabled" @click="emit('add')"><Plus :size="25" /><span v-if="addLabel">{{ addLabel }}</span></button>
  </div>
</template>
