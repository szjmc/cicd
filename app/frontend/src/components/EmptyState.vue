<template>
  <div class="cb-empty">
    <el-icon :size="22" style="margin-bottom: 8px"><component :is="icon" /></el-icon>
    <div class="cb-empty-title">{{ title }}</div>
    <div>{{ description }}</div>
    <div style="margin-top: 12px"><slot /></div>
  </div>
</template>

<script setup lang="ts">
withDefaults(defineProps<{ title: string; description?: string; icon?: string }>(), {
  description: '',
  icon: 'Box'
})
</script>
