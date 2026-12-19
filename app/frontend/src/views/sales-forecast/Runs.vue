<template>
  <div class="cb-page">
    <PageHeader title="预测结果与评估" description="每次预测保存模型版本、输入数据区间与回测指标。回测基于留出窗口，仅反映历史拟合表现，不代表未来准确率。">
      <template #actions><el-button @click="load" :loading="loading">刷新</el-button></template>
    </PageHeader>

    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">预测任务</h3></div>
      <div class="cb-card-body tight">
        <el-table :data="runs" size="small" highlight-current-row @row-click="selectRun">
          <el-table-column prop="id" label="Run" width="70" />
          <el-table-column prop="horizon_days" label="周期" width="80" align="center">
            <template #default="{ row }">{{ row.horizon_days }} 天</template>
          </el-table-column>
          <el-table-column label="模型版本" width="110">
            <template #default="{ row }">{{ row.model_version || '—' }}</template>
          </el-table-column>
          <el-table-column label="输入区间" min-width="180">
            <template #default="{ row }">{{ fmt(row.input_start) }} → {{ fmt(row.input_end) }}</template>
          </el-table-column>
          <el-table-column label="WAPE" width="90" align="right">
            <template #default="{ row }">{{ row.metrics?.wape ?? '—' }}</template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{ row }"><StatusTag :status="row.status" /></template>
          </el-table-column>
          <el-table-column prop="created_at" label="创建时间" width="170">
            <template #default="{ row }">{{ fmt(row.created_at) }}</template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <div class="cb-grid cols-2" style="margin-top: 12px">
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">预测明细 {{ selected ? `· Run #${selected}` : '' }}</h3></div>
        <div class="cb-card-body">
          <EChart v-if="chartOption" :option="chartOption" :height="250" />
          <EmptyState v-else title="请选择预测任务" description="点击上方任务查看明细曲线" />
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">回测评估记录</h3>
          <el-tag size="small" effect="plain">{{ evaluations.length }} 条</el-tag></div>
        <div class="cb-card-body tight">
          <el-table :data="evaluations" size="small" max-height="280">
            <el-table-column prop="sku_id" label="SKU" width="70" />
            <el-table-column prop="wape" label="WAPE" width="80" align="right" />
            <el-table-column prop="mae" label="MAE" width="80" align="right" />
            <el-table-column prop="rmse" label="RMSE" width="80" align="right" />
            <el-table-column prop="mape" label="MAPE" width="80" align="right" />
            <el-table-column prop="bias" label="Bias" width="80" align="right" />
            <el-table-column prop="sample_size" label="样本" width="70" align="right" />
          </el-table>
        </div>
      </section>
    </div>

    <section v-if="detailRows.length" class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head"><h3 class="cb-card-title">预测结果明细</h3>
        <span class="cb-muted">{{ detailRows.length }} 行</span></div>
      <div class="cb-card-body tight">
        <el-table :data="detailRows.slice(0, 200)" size="small" max-height="320">
          <el-table-column prop="sku_code" label="SKU" width="120" />
          <el-table-column prop="sku_id" label="SKU ID" width="90" />
          <el-table-column prop="date" label="日期" width="120" />
          <el-table-column prop="qty" label="预测销量" width="110" align="right" />
          <el-table-column prop="lower" label="下界" width="100" align="right" />
          <el-table-column prop="upper" label="上界" width="100" align="right" />
        </el-table>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import EChart from '@/components/EChart.vue'
import StatusTag from '@/components/StatusTag.vue'
import EmptyState from '@/components/EmptyState.vue'
import { forecastApi } from '@/api'

const runs = ref<any[]>([])
const evaluations = ref<any[]>([])
const detailRows = ref<any[]>([])
const selected = ref<number | null>(null)
const loading = ref(false)

const fmt = (s: string) => (s ? new Date(s).toLocaleString() : '—')

const chartOption = computed(() => {
  if (!detailRows.value.length) return null
  const bySku = new Map<string, any[]>()
  for (const r of detailRows.value) {
    const key = r.sku_code || String(r.sku_id)
    if (!bySku.has(key)) bySku.set(key, [])
    bySku.get(key)!.push(r)
  }
  const first = Array.from(bySku.entries()).slice(0, 3)
  return {
    grid: { left: 48, right: 16, top: 30, bottom: 30 },
    legend: { top: 0, textStyle: { fontSize: 10.5, color: '#5f6672' } },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: first[0]?.[1].map((r: any) => r.date) || [], axisLabel: { fontSize: 10, color: '#8b929e' } },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#eef0f3' } }, axisLabel: { fontSize: 10, color: '#8b929e' } },
    series: first.map(([k, rows]) => ({
      name: k, type: 'line', smooth: true, showSymbol: false,
      data: rows.map((r: any) => r.qty), lineStyle: { width: 2 }
    }))
  }
})

async function load() {
  loading.value = true
  try {
    const [r, e] = await Promise.all([forecastApi.runs(), forecastApi.evaluations()])
    runs.value = r
    evaluations.value = e
    const success = runs.value.find((x) => x.status === 'SUCCESS')
    if (success && !selected.value) await selectRun(success)
  } finally {
    loading.value = false
  }
}

async function selectRun(row: any) {
  selected.value = row.id
  const d = await forecastApi.runDetail(row.id)
  detailRows.value = d.results || []
}

onMounted(load)
</script>
