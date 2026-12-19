<template>
  <div class="cb-page">
    <PageHeader title="查询追踪" description="仅授权人员可见。记录每次自然语言问数的意图、生成 SQL、返回行数与耗时，用于审计与优化。" />
    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">最近查询</h3>
        <el-button size="small" @click="load" :loading="loading">刷新</el-button>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="rows" size="small" @row-click="(r:any)=>selected = r" highlight-current-row>
          <el-table-column prop="id" label="#" width="60" />
          <el-table-column prop="question" label="问题" min-width="200" show-overflow-tooltip />
          <el-table-column prop="intent" label="意图" width="170" />
          <el-table-column prop="row_count" label="行数" width="70" align="right" />
          <el-table-column prop="latency_ms" label="耗时(ms)" width="90" align="right" />
          <el-table-column label="成功" width="80" align="center">
            <template #default="{ row }"><el-tag size="small" :type="row.success ? 'success' : 'danger'">{{ row.success ? '成功' : '失败' }}</el-tag></template>
          </el-table-column>
          <el-table-column label="时间" width="170"><template #default="{ row }">{{ fmt(row.created_at) }}</template></el-table-column>
        </el-table>
      </div>
    </section>
    <section v-if="selected" class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head"><h3 class="cb-card-title">SQL 详情 #{{ selected.id }}</h3></div>
      <div class="cb-card-body">
        <div class="cb-hint info" style="margin-bottom: 10px">{{ selected.question }}</div>
        <pre class="cb-pre">{{ selected.sql_text || '—' }}</pre>
        <div v-if="selected.error_message" class="cb-hint danger" style="margin-top: 10px">{{ selected.error_message }}</div>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import { biApi } from '@/api'

const rows = ref<any[]>([])
const loading = ref(false)
const selected = ref<any>(null)
// 后端返回带时区的完整 ISO 时间，直接展示会挤成三行，这里统一到秒并本地化。
const fmt = (v: any) => {
  if (!v) return '—'
  const d = new Date(v)
  if (Number.isNaN(d.getTime())) return String(v).replace('T', ' ').slice(0, 19)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

async function load() {
  loading.value = true
  try {
    rows.value = await biApi.sqlLogs(80)
  } finally {
    loading.value = false
  }
}
onMounted(load)
</script>
