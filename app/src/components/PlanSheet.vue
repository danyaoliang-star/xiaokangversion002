<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
const props = defineProps<{ title: string; busy?: boolean }>()
const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement>()
let opener: HTMLElement | null = null
const viewportHeight = ref(window.visualViewport?.height)
function resize() { viewportHeight.value = window.visualViewport?.height }
function close() { if (!props.busy) emit('close') }
onMounted(() => {
  opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
  dialog.value?.showModal()
  window.visualViewport?.addEventListener('resize', resize)
})
onUnmounted(() => {
  window.visualViewport?.removeEventListener('resize', resize)
  if (opener?.isConnected) opener.focus({ preventScroll: true })
})
</script>
<template>
  <dialog ref="dialog" data-plan-sheet class="plan-sheet" :aria-label="title" :style="{ maxHeight: viewportHeight ? viewportHeight - 12 + 'px' : undefined }"
    @cancel.prevent="close" @click="event => { if (event.target === dialog && event.clientY < dialog!.getBoundingClientRect().top) close() }">
    <header><h2>{{ title }}</h2><button type="button" class="text-link" :disabled="busy" @click="close">关闭</button></header>
    <slot />
  </dialog>
</template>
<style scoped>
.plan-sheet{position:fixed;inset:auto 0 0;margin:0 auto;width:min(100%,32rem);max-width:100%;box-sizing:border-box;max-height:90vh;overflow:auto;overscroll-behavior:contain;border:0;border-radius:20px 20px 0 0;background:white;color:inherit;padding:16px 16px max(18px,env(safe-area-inset-bottom))}
.plan-sheet::backdrop{background:rgba(28,22,55,.38)}
.plan-sheet header{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:10px}
.plan-sheet header button{flex:none}
</style>
