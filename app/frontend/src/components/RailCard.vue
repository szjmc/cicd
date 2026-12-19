<template>
  <section class="cb-rail-card">
    <div class="cb-rail-head">
      <h3 class="cb-rail-title">{{ title }}</h3>
      <span v-if="more" class="cb-rail-more" @click="$emit('more')">{{ more }}</span>
      <slot name="extra" />
    </div>
    <div class="cb-rail-body">
      <slot />
    </div>
  </section>
</template>

<script setup lang="ts">
defineProps<{ title: string; more?: string }>()
defineEmits<{ (e: 'more'): void }>()
</script>
