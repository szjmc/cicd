<template>
  <el-tag :type="tagType" size="small" effect="light" disable-transitions>{{ label || status }}</el-tag>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ status: string; label?: string }>()

const MAP: Record<string, string> = {
  SUCCESS: 'success', PASSED: 'success', APPROVED: 'success', PASS: 'success', SHIPPED: 'success',
  PUBLISHED: 'success', CONFIRMED: 'success', OPEN: 'warning', PENDING: 'warning',
  PENDING_APPROVAL: 'warning', READY_FOR_REVIEW: 'warning', PENDING_CONFIRM: 'warning',
  RUNNING: 'primary', EXECUTING: 'primary', IN_TRANSIT: 'primary',
  FAILED: 'danger', REJECTED: 'danger', UNKNOWN: 'danger', CANCELLED: 'info', FAIL: 'danger',
  PURCHASE_ORDERED: 'warning', INSPECTED: 'warning', PARTIAL: 'warning',
  RECEIVED: 'info', CLOSED: 'info', DRAFT: 'info', NOT_CONFIGURED: 'info', SENT: 'success'
}

const tagType = computed(() => (MAP[props.status] as any) || 'info')
</script>
