<template>
  <div class="cb-page-head">
    <div>
      <h1 class="cb-page-title">{{ title }}</h1>
      <p v-if="description" class="cb-page-desc">{{ description }}</p>
      <slot name="meta" />
    </div>
    <div class="cb-page-actions"><slot name="actions" /></div>
  </div>
</template>

<script setup lang="ts">
defineProps<{ title: string; description?: string }>()
</script>

<style scoped>
.cb-page-actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
</style>
