<template>
  <div class="cb-page">
    <PageHeader title="回测与多模型对比"
      description="同一 SKU 的全部候选算法在留出窗口上逐折回测，按 WAPE/MAE/RMSE/Bias + 稳定性 + 成本综合打分排名。回测只反映历史拟合，不代表未来准确率。">
      <template #actions>
        <el-select v-model="taskId" filterable placeholder="选择预测任务" size="small" style="width: 300px"
          @change="loadTask">
          <el-option v-for="t in tasks" :key="t.id" :value="t.id"
            :label="`#${t.id} · ${t.sku_code || ('SKU ' + t.sku_id)} · ${t.horizon_days}天 · ${t.status}`" />
        </el-select>
        <el-button @click="loadTask(taskId)" :loading="loading">加载</el-button>
      </template>
    </PageHeader>

    <div v-if="detail" class="cb-grid cols-4">
      <StatTile label="任务" :value="`#${detail.task.id}`" :sub="detail.task.task_no" />
      <StatTile label="选中算法" :value="detail.task.selected_algorithm || '—'"
        :sub="`需求画像 ${profile.profile || '—'}`" tone="success" />
      <StatTile label="候选算法" :value="String(backtests.length)" :sub="`${okCount} 个回测成功`" />
      <StatTile label="综合 WAPE" :value="num(detail.task.metrics?.wape, 3)"
        :hint="`留出 ${detail.task.metrics?.sample_size ?? '—'} 个点 / ${detail.task.metrics?.fold_count ?? '—'} 折`" />
    </div>

    <section v-if="detail" class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head">
        <h3 class="cb-card-title">选型理由</h3>
        <span class="cb-muted">由后端记录，非前端推断</span>
      </div>
      <div class="cb-card-body">
        <TaskProgress :title="`任务 ${detail.task.task_no}`" :task-id="detail.task.id"
          :status="detail.task.status" :elapsed="detail.task.duration_ms"
          :message="`候选 ${backtests.length} 个算法 · ${detail.task.metrics?.fold_count ?? '—'} 折留出回测`" />
        <div class="reason" style="margin-top: 12px">{{ detail.selection_reason || '—' }}</div>
        <div class="profile-row">
          <span class="cb-mono">ADI={{ num(profile.adi, 2) }}</span>
          <span class="cb-mono">CV²={{ num(profile.cv2, 2) }}</span>
          <span class="cb-mono">零占比={{ num((profile.zero_ratio ?? 0) * 100, 1) }}%</span>
          <span class="cb-mono">趋势强度={{ num(profile.trend_strength, 3) }}</span>
          <span class="cb-mono">季节强度={{ num(profile.seasonality_strength, 3) }}</span>
        </div>
      </div>
    </section>

    <div v-if="detail" class="two-col" style="margin-top: 12px">
      <section class="cb-card">
        <div class="cb-card-head">
          <h3 class="cb-card-title">候选算法指标对比</h3>
          <span class="cb-muted">排名第 1 为最终选中</span>
        </div>
        <div class="cb-card-body tight">
          <MetricCompare :rows="backtests" />
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head">
          <h3 class="cb-card-title">历史 + 预测 + 区间</h3>
          <span class="cb-muted">{{ history.length }} 天历史 · {{ results.length }} 天预测</span>
        </div>
        <div class="cb-card-body tight">
          <ForecastChart :history="history" :forecast="results" :height="280" title="日销量" />
        </div>
      </section>
    </div>

    <section v-if="detail" class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head">
        <h3 class="cb-card-title">数据质量</h3>
        <span class="cb-muted">零销量/缺货/异常会削弱回测可信度</span>
      </div>
      <div class="cb-card-body">
        <div class="quality-row">
          <div v-for="(v, k) in quality.flag_counts || {}" :key="k" class="q-item">
            <span class="q-label">{{ k }}</span>
            <span class="q-value">{{ v }}</span>
          </div>
        </div>
        <div class="quality-meta cb-muted">
          可用行 {{ quality.usable_rows ?? '—' }} / {{ quality.rows ?? '—' }}（{{ num((quality.usable_ratio ?? 0) * 100, 1) }}%）·
          零值 {{ quality.nonzero_days ?? '—' }} 个非零日 ·
          异常 {{ quality.outlier_rows ?? 0 }} 行
        </div>
      </div>
    </section>

    <DataTable title="全部回测记录" :rows="allBacktests" :total="allTotal" :page="page" :page-size="pageSize"
      :loading="listLoading" sub="跨任务的回测历史（分页）" empty-text="还没有回测记录"
      empty-hint="在「预测引擎」发起一次 AUTO 任务后即可看到" @page="onPage">
      <el-table :data="allBacktests" size="small">
        <el-table-column prop="task_id" label="任务" width="80" />
        <el-table-column prop="algorithm" label="算法" width="140">
          <template #default="{ row }"><span class="cb-mono">{{ row.algorithm }}</span></template>
        </el-table-column>
        <el-table-column prop="family" label="家族" width="120" />
        <el-table-column prop="horizon_days" label="周期" width="80" align="center">
          <template #default="{ row }">{{ row.horizon_days }} 天</template>
        </el-table-column>
        <el-table-column label="WAPE" width="96" align="right">
          <template #default="{ row }">{{ num(row.aggregate?.wape, 4) }}</template>
        </el-table-column>
        <el-table-column label="MAE" width="90" align="right">
          <template #default="{ row }">{{ num(row.aggregate?.mae, 3) }}</template>
        </el-table-column>
        <el-table-column label="折数" width="80" align="right">
          <template #default="{ row }">{{ row.aggregate?.fold_count ?? row.windows ?? '—' }}</template>
        </el-table-column>
        <el-table-column prop="rank" label="排名" width="80" align="right" />
        <el-table-column label="状态" width="90">
          <template #default="{ row }"><StatusTag :status="row.status" /></template>
        </el-table-column>
      </el-table>
    </DataTable>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import StatusTag from '@/components/StatusTag.vue'
import DataTable from '@/components/DataTable.vue'
import MetricCompare from '@/components/MetricCompare.vue'
import ForecastChart from '@/components/ForecastChart.vue'
import TaskProgress from '@/components/TaskProgress.vue'
import { forecastEngineApi, supplyApi } from '@/api'

const tasks = ref<any[]>([])
const taskId = ref<number | undefined>()
const detail = ref<any>(null)
const history = ref<any[]>([])
const loading = ref(false)

const allBacktests = ref<any[]>([])
const allTotal = ref(0)
const page = ref(1)
const pageSize = ref(20)
const listLoading = ref(false)

const backtests = computed<any[]>(() => (detail.value?.backtests || []).slice().sort((a: any, b: any) => (a.rank ?? 99) - (b.rank ?? 99)))
const results = computed<any[]>(() => detail.value?.results || [])
const profile = computed<any>(() => detail.value?.profile || {})
const quality = computed<any>(() => detail.value?.quality_report || {})
const okCount = computed(() => backtests.value.filter((b: any) => b.status === 'OK').length)
const selectedSku = computed(() => detail.value?.task?.sku_id)

function num(v: any, digits = 3) {
  return typeof v === 'number' && Number.isFinite(v) ? v.toFixed(digits) : '—'
}

async function loadTask(id?: number) {
  if (!id) return
  loading.value = true
  try {
    detail.value = await forecastEngineApi.task(id)
    const skuId = detail.value?.task?.sku_id
    if (skuId) {
      const series: any = await supplyApi.series(skuId, 60)
      // 同一 SKU 在多个店铺各有记录：按日期汇总净销量后再画图
      const byDate = new Map<string, number>()
      for (const p of series?.series || []) {
        const d = String(p.date || p.sales_date)
        const q = Number(p.net_qty ?? p.qty ?? 0)
        byDate.set(d, (byDate.get(d) || 0) + q)
      }
      history.value = [...byDate.entries()]
        .sort((a, b) => (a[0] < b[0] ? -1 : 1))
        .map(([date, qty]) => ({ date, qty: Number(qty.toFixed(3)) }))
        .slice(-45)
    }
  } finally { loading.value = false }
}

async function loadList() {
  listLoading.value = true
  try {
    const res: any = await forecastEngineApi.backtests({ page: page.value, page_size: pageSize.value })
    // 该接口返回裸数组（不分区），分页在前端按页切片
    const all: any[] = Array.isArray(res) ? res : (res?.items || [])
    allTotal.value = all.length
    const start = (page.value - 1) * pageSize.value
    allBacktests.value = all.slice(start, start + pageSize.value)
  } finally { listLoading.value = false }
}

function onPage(p: number) { page.value = p; loadList() }

onMounted(async () => {
  const res = await forecastEngineApi.tasks({ page: 1, page_size: 20 })
  tasks.value = (res.items || []).filter((t: any) => t.status === 'SUCCESS')
  if (tasks.value.length) {
    taskId.value = tasks.value[0].id
    await loadTask(taskId.value)
  }
  await loadList()
})

void selectedSku
</script>

<style scoped>
.reason { font-size: 12.5px; line-height: 1.75; color: var(--cb-text-secondary); }
.profile-row { display: flex; flex-wrap: wrap; gap: 14px; margin-top: 10px; font-size: 10.5px; color: var(--cb-text-muted); }
.two-col { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; }
.two-col > * { min-width: 0; }
.quality-row { display: flex; flex-wrap: wrap; gap: 10px; }
.q-item { display: flex; flex-direction: column; padding: 8px 14px; border: 1px solid var(--cb-border);
  border-radius: 8px; background: var(--cb-surface-2); min-width: 96px; }
.q-label { font-size: 10px; color: var(--cb-text-muted); letter-spacing: .04em; }
.q-value { font-size: 16px; font-weight: 650; margin-top: 2px; }
.quality-meta { font-size: 10.5px; margin-top: 10px; }
</style>
