<script setup lang="ts">
import { computed, h } from 'vue'
import { markdownBlocks } from '../markdown'
const props = defineProps<{ content: string }>()
const nodes = computed(() => markdownBlocks(props.content))
const Content = () => h('div', { class: 'markdown-message' }, nodes.value)
</script>
<template><Content /></template>
