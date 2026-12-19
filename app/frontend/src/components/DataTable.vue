<template>
  <section class="cb-card dt">
    <div class="cb-card-head">
      <h3 class="cb-card-title">{{ title }}</h3>
      <div class="dt-head-right">
        <span v-if="sub" class="cb-muted">{{ sub }}</span>
        <slot name="actions" />
      </div>
    </div>
    <div class="cb-card-body tight">
      <div v-if="loading" class="dt-loading"><el-skeleton :rows="4" animated /></div>
      <EmptyState v-else-if="!rows.length" :title="emptyText" :description="emptyHint" />
      <slot v-else />
      <div v-if="pager && rows.length" class="dt-pager">
        <el-pagination background layout="total, sizes, prev, pager, next" :total="total"
          :page-size="pageSize" :page-sizes="[10, 20, 50, 100]" :current-page="page"
          @current-change="(p: number) => emit('page', p)"
          @size-change="(s: number) => emit('size', s)" />
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import EmptyState from './EmptyState.vue'

const props = withDefaults(defineProps<{
  title: string
  rows: any[]
  total?: number
  page?: number
  pageSize?: number
  loading?: boolean
  sub?: string
  emptyText?: string
  emptyHint?: string
  pager?: boolean
}>(), {
  total: 0, page: 1, pageSize: 20, loading: false, pager: true,
  emptyText: '暂无数据', emptyHint: ''
})

const emit = defineEmits<{ (e: 'page', p: number): void; (e: 'size', s: number): void }>()
// 供模板里判断用（避免 TS 未使用告警）
void props
</script>

<style scoped>
.dt-head-right { display: flex; align-items: center; gap: 8px; }
.dt-loading { padding: 8px 4px; }
.dt-pager { display: flex; justify-content: flex-end; padding: 10px 0 2px; }
</style>
