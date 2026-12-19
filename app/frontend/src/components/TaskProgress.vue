<template>
  <div class="tp" :class="{ compact }">
    <div class="tp-head">
      <span class="tp-title">{{ title }}<span v-if="taskId" class="cb-mono tp-id">#{{ taskId }}</span></span>
      <StatusTag :status="statusValue" />
    </div>
    <el-progress :percentage="percent" :status="progressStatus" :stroke-width="compact ? 6 : 10"
      :show-text="!compact" />
    <div class="tp-meta">
      <span class="cb-muted">{{ statusValue }}</span>
      <span v-if="elapsed != null" class="cb-muted">· {{ elapsed }} ms</span>
      <span v-if="message" class="tp-msg">{{ message }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import StatusTag from './StatusTag.vue'

const props = withDefaults(defineProps<{
  title?: string
  taskId?: number | string
  status?: string
  progress?: number | null
  elapsed?: number | null
  message?: string
  compact?: boolean
}>(), { title: '任务', status: 'PENDING', progress: null, elapsed: null, message: '', compact: false })

const statusValue = computed(() => (props.status || 'PENDING').toUpperCase())
const percent = computed(() => {
  if (typeof props.progress === 'number') return Math.max(0, Math.min(100, Math.round(props.progress)))
  const s = statusValue.value
  if (['SUCCESS', 'DONE', 'FINISHED', 'PUBLISHED'].includes(s)) return 100
  if (['FAILED', 'CANCELLED', 'REJECTED'].includes(s)) return 100
  if (['RUNNING', 'EXECUTING', 'PROCESSING'].includes(s)) return 60
  return 5
})
const progressStatus = computed(() => {
  const s = statusValue.value
  if (['SUCCESS', 'DONE', 'FINISHED'].includes(s)) return 'success'
  if (['FAILED', 'CANCELLED', 'REJECTED'].includes(s)) return 'exception'
  return undefined
})
</script>

<style scoped>
.tp { display: flex; flex-direction: column; gap: 6px; }
.tp-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.tp-title { font-size: 12.5px; font-weight: 600; }
.tp-id { font-size: 10.5px; color: var(--cb-text-muted); margin-left: 6px; }
.tp-meta { display: flex; gap: 6px; font-size: 10.5px; align-items: center; }
.tp-msg { color: var(--cb-text-secondary); }
.tp.compact .tp-meta { display: none; }
</style>
