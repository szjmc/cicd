<template>
  <div class="cb-hint" :class="{ info: tone === 'info' }">
    <strong>{{ title }}</strong>
    <span v-if="text"> · {{ text }}</span>
    <slot />
  </div>
</template>

<script setup lang="ts">
withDefaults(defineProps<{ title: string; text?: string; tone?: 'warn' | 'info' }>(), { tone: 'warn' })
</script>
