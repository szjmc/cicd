<template>
  <div class="mc">
    <el-table :data="rows" size="small" :row-class-name="rowClass" max-height="360">
      <el-table-column label="#" width="52">
        <template #default="{ row }">
          <span class="mc-rank" :class="{ best: row.rank === 1 }">{{ row.rank ?? '—' }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="algorithm" label="算法" width="150">
        <template #default="{ row }">
          <span class="cb-mono">{{ row.algorithm }}</span>
          <el-tag v-if="row.rank === 1" size="small" type="success" style="margin-left: 6px">选中</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="family" label="家族" width="110" />
      <el-table-column label="WAPE" width="96" align="right">
        <template #default="{ row }">{{ num(row.aggregate?.wape, 4) }}</template>
      </el-table-column>
      <el-table-column label="MAE" width="92" align="right">
        <template #default="{ row }">{{ num(row.aggregate?.mae, 3) }}</template>
      </el-table-column>
      <el-table-column label="RMSE" width="92" align="right">
        <template #default="{ row }">{{ num(row.aggregate?.rmse, 3) }}</template>
      </el-table-column>
      <el-table-column label="Bias" width="92" align="right">
        <template #default="{ row }">
          <span :class="Math.abs(row.aggregate?.bias ?? 0) > 0.2 ? 'mc-bad' : ''">
            {{ num(row.aggregate?.bias, 3) }}
          </span>
        </template>
      </el-table-column>
      <el-table-column label="综合分" width="104" align="right">
        <template #default="{ row }">{{ num(row.final_score, 4) }}</template>
      </el-table-column>
      <el-table-column label="稳定性" width="92" align="right">
        <template #default="{ row }">{{ num(row.stability_score, 3) }}</template>
      </el-table-column>
      <el-table-column label="状态" width="88">
        <template #default="{ row }"><StatusTag :status="row.status" /></template>
      </el-table-column>
    </el-table>
    <div class="mc-note cb-muted">
      综合分越低越好；WAPE/MAE/RMSE 相对留出窗口（fold）计算，仅反映历史拟合，不代表未来准确率。
    </div>
  </div>
</template>

<script setup lang="ts">
import StatusTag from './StatusTag.vue'

defineProps<{ rows: any[] }>()

function num(v: any, digits = 3) {
  return typeof v === 'number' && Number.isFinite(v) ? v.toFixed(digits) : '—'
}
function rowClass({ row }: { row: any }) {
  return row.rank === 1 ? 'mc-best-row' : ''
}
</script>

<style scoped>
.mc-rank { font-variant-numeric: tabular-nums; color: var(--cb-text-muted); }
.mc-rank.best { color: var(--el-color-success); font-weight: 700; }
.mc-bad { color: var(--el-color-warning); }
.mc-note { font-size: 10.5px; margin-top: 8px; line-height: 1.6; }
:deep(.mc-best-row) { --el-table-tr-bg-color: var(--el-color-success-light-9); }
</style>
