<script setup lang="ts">
import { computed } from 'vue'
const props = defineProps<{ memberId: number; relation?: string }>()
const variant = computed(() => Math.abs(props.memberId) % 4)
const longHair = computed(() => /母|妈|奶|祖母|女|妻|姐|妹/.test(props.relation || ''))
const silver = computed(() => /祖|爷|奶/.test(props.relation || ''))
const hair = computed(() => silver.value ? '#8a94a6' : '#28374f')
const shirts = ['#4385df', '#7c9bd8', '#7395cf', '#5e83cb']
</script>
<template>
  <svg class="member-avatar" viewBox="0 0 64 64" aria-hidden="true" focusable="false">
    <rect width="64" height="64" rx="21" fill="#dcedff" />
    <circle cx="48" cy="14" r="20" fill="#edf7ff" opacity=".7" />
    <path v-if="longHair" d="M15 29c0-16 7-22 17-22s18 7 18 22l2 21H12z" :fill="hair" />
    <path d="M10 64c1-13 9-21 22-21s21 8 22 21" :fill="shirts[variant]" />
    <path d="m25 44 7 10 7-10-4-5h-7z" fill="#f0bb9a" />
    <path d="m25 45 7 9-5 5-7-12m19-2-7 9 5 5 7-12" fill="#f6faff" />
    <ellipse cx="18" cy="29" rx="4" ry="6" fill="#efba98" />
    <ellipse cx="46" cy="29" rx="4" ry="6" fill="#efba98" />
    <path d="M18 24c0-10 6-15 14-15s14 5 14 15v10c0 10-6 15-14 15S18 42 18 34z" fill="#ffdbb8" />
    <path v-if="longHair" d="M16 27C13 11 24 6 33 8c12-1 17 9 15 21-5-3-11-10-12-14-3 6-11 9-20 12" :fill="hair" />
    <path v-else d="M16 27C11 11 24 6 33 8l7-2-2 4c11 1 13 11 10 20l-5-10c-7 2-14-1-16-4-1 5-5 9-11 11" :fill="hair" />
    <path d="M24 29q3-2 6 0m5 0q3-2 6 0" fill="none" :stroke="hair" stroke-width="1.5" stroke-linecap="round" />
    <ellipse cx="27" cy="32" rx="1.6" ry="2.1" fill="#2a3850" />
    <ellipse cx="38" cy="32" rx="1.6" ry="2.1" fill="#2a3850" />
    <path v-if="variant === 0 || variant === 3" d="M19 30h12v7H20zm15 0h12l-1 7H34zm-3 2h3" fill="none" stroke="#69788e" stroke-width="1.4" stroke-linejoin="round" />
    <path d="m32 33-1 5h3" fill="none" stroke="#dfaa86" stroke-width="1.2" stroke-linecap="round" />
    <path d="M28 41q4 4 8 0" fill="none" stroke="#bf7a6c" stroke-width="1.5" stroke-linecap="round" />
    <circle cx="23" cy="38" r="3" fill="#eeab9d" opacity=".35" /><circle cx="42" cy="38" r="3" fill="#eeab9d" opacity=".35" />
  </svg>
</template>
