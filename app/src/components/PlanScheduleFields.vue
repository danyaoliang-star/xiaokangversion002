<script setup lang="ts">
import { weekdayLabels } from '../health-overview'

const props = defineProps<{ disabled?: boolean; lockWeekdays?: boolean }>()
const weekdays = defineModel<number | null>('weekdays', { default: null })
const reminder = defineModel<string | null>('reminder', { default: null })
function toggle(index: number) {
  const next = (weekdays.value ?? 127) ^ (1 << index)
  if (next) weekdays.value = next === 127 ? null : next
}
</script>

<template>
  <div class="schedule-fields">
    <fieldset :disabled="props.disabled || props.lockWeekdays">
      <legend>每周执行日</legend>
      <div class="schedule-days">
        <button v-for="(day, index) in weekdayLabels" :key="day" type="button" class="secondary"
          :aria-label="'周' + day" :aria-pressed="Boolean((weekdays ?? 127) & (1 << index))" @click="toggle(index)">{{ day }}</button>
      </div>
    </fieldset>
    <label>站内提醒时间<input v-model="reminder" type="time" :disabled="props.disabled"></label>
  </div>
</template>

<style scoped>
.schedule-fields{display:grid;gap:8px;min-width:0}
.schedule-fields fieldset{border:0;padding:0;min-width:0;margin:0}
.schedule-fields legend{margin-bottom:6px}
.schedule-days{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:4px}
.schedule-days button{padding:4px 0;min-width:0;justify-content:center;min-height:36px}
.schedule-days button[aria-pressed=true]{background:#e4e5ff;color:#363b96;border-color:#cacaf5}
.schedule-fields label{display:grid;gap:4px}
.schedule-fields input{width:100%;min-width:0}
</style>
