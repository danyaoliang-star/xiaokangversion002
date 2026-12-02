<script setup lang="ts">
import { computed, h } from 'vue'
import { markdownBlocks } from '../markdown'
const props = defineProps<{ content: string; citations?: Record<string, { label: string; title: string; target: string }> }>()
const emit = defineEmits<{ citation: [id: string] }>()
const nodes = computed(() => markdownBlocks(props.content.replace(/\[(?:KB|REPORT)(?:-\d*)?$/, ''), id => {
  const source = props.citations?.[id]
  if (!source) return ''
  return h('a', {
    href: `#${source.target}`, class: 'chat-citation', 'aria-label': `查看依据 ${source.title}`,
    title: source.title,
    onClick: (event: MouseEvent) => {
      event.preventDefault()
      emit('citation', id)
    },
  }, source.label)
}))
const Content = () => h('div', { class: 'markdown-message' }, nodes.value)
</script>
<template><Content /></template>
