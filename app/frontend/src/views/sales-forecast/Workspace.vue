<template>
  <div class="cb-page">
    <PageHeader title="销量预测工作台" description="选择 SKU 与模型执行 7/14/30 天预测。执行前会校验模型依赖与历史数据；结果保存模型版本、输入区间与回测指标。">
      <template #actions>
        <el-button @click="$router.push('/sales-forecast/models')">模型管理</el-button>
        <el-button @click="$router.push('/sales-forecast/runs')">结果与评估</el-button>
      </template>
    </PageHeader>

    <div class="fc-layout">
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">选择 SKU</h3>
          <span class="cb-muted">{{ skus.length }}</span></div>
        <div class="cb-card-body tight">
          <el-table :data="skus" size="small" highlight-current-row @row-click="selectSku" max-height="420">
            <el-table-column prop="sku_code" label="SKU" width="110" />
            <el-table-column prop="id" label="ID" width="60" />
          </el-table>
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head">
          <h3 class="cb-card-title">历史销量 {{ activeSku ? `· ${activeSku.sku_code}` : '' }}</h3>
          <div style="display: flex; gap: 8px; align-items: center">
            <el-radio-group v-model="days" size="small" @change="loadHistory">
              <el-radio-button :value="30">30 天</el-radio-button>
              <el-radio-button :value="60">60 天</el-radio-button>
              <el-radio-button :value="90">90 天</el-radio-button>
            </el-radio-group>
          </div>
        </div>
        <div class="cb-card-body">
          <template v-if="history">
            <div class="history-stats">
              <div><span class="cb-muted">区间总销量</span><div class="hs-val">{{ history.total_qty }}</div></div>
              <div><span class="cb-muted">日均</span><div class="hs-val">{{ (history.total_qty / days).toFixed(1) }}</div></div>
              <div><span class="cb-muted">非零天数</span><div class="hs-val">{{ nonZeroDays }}</div></div>
            </div>
            <EChart :option="historyOption" :height="240" />
            <div class="cb-hint" style="margin-top: 8px">{{ history.stockout_note }}</div>
          </template>
          <EmptyState v-else title="请选择 SKU" description="左侧选择 SKU 查看历史销量" />
        </div>
      </section>
    </div>

    <section class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head"><h3 class="cb-card-title">执行预测</h3></div>
      <div class="cb-card-body">
        <div class="run-form">
          <div class="field">
            <label>模型</label>
            <el-select v-model="modelId" style="width: 220px" placeholder="选择模型">
              <el-option v-for="m in models" :key="m.id" :label="`${m.code} · ${m.name}`" :value="m.id"
                         :disabled="!m.is_enabled || !m.executable">
                <div class="opt">
                  <span>{{ m.code }} · {{ m.name }}</span>
                  <el-tag v-if="!m.executable" size="small" type="warning">依赖缺失</el-tag>
                  <el-tag v-else-if="!m.is_enabled" size="small" type="info">未启用</el-tag>
                </div>
              </el-option>
            </el-select>
          </div>
          <div class="field">
            <label>预测周期</label>
            <el-radio-group v-model="horizon">
              <el-radio-button :value="7">7 天</el-radio-button>
              <el-radio-button :value="14">14 天</el-radio-button>
              <el-radio-button :value="30">30 天</el-radio-button>
            </el-radio-group>
          </div>
          <div class="field">
            <label>执行方式</label>
            <el-switch v-model="asyncMode" active-text="后台任务队列" />
          </div>
          <el-button v-permission="buttonPermissionCode('/sales-forecast', 'run-forecast')" type="primary" :loading="running" @click="execute">执行预测</el-button>
        </div>

        <div v-if="runResult" class="run-result">
          <div class="rr-head">
            <StatusTag :status="runResult.status" />
            <span class="cb-muted">Run #{{ runResult.run_id }} · {{ runResult.model_code }} v{{ runResult.model_version }} · {{ runResult.horizon_days }} 天</span>
            <span class="cb-muted" v-if="runResult.results_created">生成 {{ runResult.results_created }} 条预测</span>
          </div>
          <div v-if="runResult.error" class="cb-hint danger">{{ runResult.error }}</div>
          <template v-else>
            <div class="metric-grid">
              <div v-for="m in metricTiles" :key="m.key" class="metric-tile">
                <div class="cb-muted">{{ m.label }}</div>
                <div class="mt-val">{{ runResult.metrics?.[m.key] ?? '—' }}</div>
              </div>
            </div>
            <div class="cb-hint" style="margin-top: 8px">{{ runResult.metrics?.note || '回测基于留出窗口，不代表未来准确率' }}</div>
            <div v-if="runResult.skipped?.length" style="margin-top: 8px">
              <el-alert v-for="(s, i) in runResult.skipped.slice(0, 5)" :key="i" type="info" :closable="false"
                        :title="`SKU ${s.sku_id} 跳过：${s.reason}`" show-icon style="margin-bottom: 4px" />
            </div>
            <el-button size="small" style="margin-top: 10px" @click="$router.push('/sales-forecast/runs')">查看预测结果明细</el-button>
          </template>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import EChart from '@/components/EChart.vue'
import StatusTag from '@/components/StatusTag.vue'
import EmptyState from '@/components/EmptyState.vue'
import { forecastApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const skus = ref<any[]>([])
const models = ref<any[]>([])
const activeSku = ref<any>(null)
const history = ref<any>(null)
const days = ref(90)
const modelId = ref<number | undefined>(undefined)
const horizon = ref(7)
const asyncMode = ref(false)
const running = ref(false)
const runResult = ref<any>(null)

const nonZeroDays = computed(() => (history.value?.series || []).filter((s: any) => s.qty > 0).length)

const historyOption = computed(() => {
  const series = history.value?.series || []
  if (!series.length) return {}
  return {
    grid: { left: 48, right: 16, top: 16, bottom: 30 },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: series.map((s: any) => s.date), axisLabel: { color: '#8b929e', fontSize: 10, interval: Math.ceil(series.length / 8) } },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#eef0f3' } }, axisLabel: { color: '#8b929e', fontSize: 10 } },
    series: [{ type: 'bar', data: series.map((s: any) => s.qty), itemStyle: { color: '#7b93f0' }, barMaxWidth: 10 }]
  }
})

const metricTiles = [
  { key: 'wape', label: 'WAPE (%)' }, { key: 'mae', label: 'MAE' }, { key: 'rmse', label: 'RMSE' },
  { key: 'mape', label: 'MAPE (%)' }, { key: 'bias', label: 'Bias' }, { key: 'skus_evaluated', label: '评估 SKU 数' }
]

async function loadBase() {
  const [s, m] = await Promise.all([forecastApi.skus(), forecastApi.models()])
  skus.value = s
  models.value = m
  const first = models.value.find((x) => x.is_enabled && x.executable)
  if (first) modelId.value = first.id
  if (skus.value.length) await selectSku(skus.value[0])
}

async function selectSku(row: any) {
  activeSku.value = row
  await loadHistory()
}

async function loadHistory() {
  if (!activeSku.value) return
  history.value = await forecastApi.history(activeSku.value.id, days.value)
}

async function execute() {
  if (!modelId.value) return ElMessage.warning('请选择模型')
  running.value = true
  try {
    const r = await forecastApi.run({ model_id: modelId.value, horizon_days: horizon.value, async_mode: asyncMode.value })
    if (r.async) {
      ElMessage.success(`已提交后台任务 #${r.task_id}，可在任务中心查看进度`)
      runResult.value = { status: 'PENDING', run_id: r.run_id, horizon_days: horizon.value, metrics: {} }
    } else {
      runResult.value = r
      if (r.status === 'SUCCESS') ElMessage.success('预测完成')
    }
  } finally {
    running.value = false
  }
}

onMounted(loadBase)
</script>

<style scoped>
.fc-layout { display: grid; grid-template-columns: 260px minmax(0, 1fr); gap: 12px; align-items: start; }
.history-stats { display: flex; gap: 32px; margin-bottom: 8px; }
.hs-val { font-size: 18px; font-weight: 600; margin-top: 2px; }
.run-form { display: flex; gap: 18px; align-items: flex-end; flex-wrap: wrap; }
.field { display: flex; flex-direction: column; gap: 6px; }
.field label { font-size: 11.5px; color: var(--cb-text-secondary); }
.opt { display: flex; justify-content: space-between; gap: 10px; align-items: center; }
.run-result { margin-top: 16px; border-top: 1px dashed var(--cb-border); padding-top: 14px; }
.rr-head { display: flex; gap: 10px; align-items: center; margin-bottom: 10px; flex-wrap: wrap; }
.metric-grid { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 8px; }
.metric-tile { border: 1px solid var(--cb-border); border-radius: 6px; padding: 8px 10px; background: #fafbfc; }
.mt-val { font-size: 15px; font-weight: 600; margin-top: 2px; }
@media (max-width: 1200px) { .fc-layout { grid-template-columns: 1fr; } .metric-grid { grid-template-columns: repeat(3, 1fr); } }
</style>
