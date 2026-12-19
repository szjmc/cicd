<template>
  <div class="cb-page">
    <PageHeader
      title="预测闭环：实际采集 · 人工修正 · JSON 导出"
      description="从真实订单采集实际销量回填预测结果；采集不到实际值的日期保持空值（不补零）；人工修正只改实际值、预测值保持不变，且必须写明原因。"
    >
      <template #actions>
        <el-button size="small" @click="loadRuns" :loading="loadingRuns">刷新任务</el-button>
      </template>
    </PageHeader>

    <el-alert type="info" :closable="false" show-icon style="margin-bottom: 12px">
      <template #title>
        「实际值」为空表示该日期没有采集到真实销量，不代表销量为 0；预测值永远不被人工修改，以保证可复现。
      </template>
    </el-alert>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">选择预测运行</h3>
      </div>
      <div class="cb-card-body">
        <el-select v-model="runId" filterable style="width: 100%" placeholder="选择一次预测运行">
          <el-option v-for="r in runs" :key="r.id"
                     :label="`#${r.id} · ${r.status} · ${r.horizon_days} 天 · ${r.created_at || ''}`"
                     :value="r.id" />
        </el-select>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px">
          <el-button v-permission="buttonPermissionCode('/sales-forecast', 'collect-actuals')" type="primary" :disabled="!runId" :loading="collecting" @click="collect">
            采集实际销量
          </el-button>
          <el-button :disabled="!runId" :loading="exporting" @click="exportJson">
            导出 JSON 留痕
          </el-button>
          <el-button :disabled="!runId" @click="loadResults">刷新结果</el-button>
        </div>
        <el-alert v-if="notice" :title="notice" type="success" :closable="false" show-icon style="margin-top: 10px" />
        <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon style="margin-top: 10px" />
      </div>
    </section>

    <section v-if="collectSummary" class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head"><h3 class="cb-card-title">采集概况</h3></div>
      <div class="cb-card-body">
        <div class="cb-grid cols-4">
          <StatTile label="已回填" :value="collectSummary.updated ?? 0" hint="采集到真实销量" />
          <StatTile label="未采集到" :value="collectSummary.missing ?? 0" hint="保持空值，不补零" />
          <StatTile label="有销量的天数" :value="collectSummary.actual_days ?? 0" hint="订单去重后的天数" />
          <StatTile label="计入的订单状态" :value="(collectSummary.order_statuses || []).length" hint="仅已付款及之后" />
        </div>
        <div class="cb-hint info" style="margin-top: 10px">{{ collectSummary.notice }}</div>
      </div>
    </section>

    <section v-if="results.length" class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head">
        <h3 class="cb-card-title">逐条结果</h3>
        <span class="cb-muted">共 {{ results.length }} 条</span>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="results" size="small">
          <el-table-column prop="sku_code" label="SKU" width="140" show-overflow-tooltip />
          <el-table-column prop="date" label="日期" width="120" />
          <el-table-column prop="qty" label="预测值" width="100" align="right" />
          <el-table-column label="实际值" width="110" align="right">
            <template #default="{ row }">
              <span v-if="row.actual_qty !== null && row.actual_qty !== undefined">{{ row.actual_qty }}</span>
              <span v-else class="cb-muted">未采集</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="150">
            <template #default="{ row }">
              <el-tag v-if="row.prediction_status === 'MANUAL_CORRECTED'" size="small" type="warning">人工修正</el-tag>
              <el-tag v-else-if="row.prediction_status === 'ACTUAL'" size="small" type="success">已采集</el-tag>
              <el-tag v-else size="small" type="info">仅预测</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="110" align="right">
            <template #default="{ row }">
              <el-button v-permission="buttonPermissionCode('/sales-forecast', 'correct-actuals')" link size="small" @click="openCorrect(row)">人工修正</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <el-dialog v-model="correctDialog" title="人工修正实际值" width="460px">
      <el-form label-position="top">
        <el-form-item label="预测值（不可修改）">
          <el-input :model-value="correctTarget?.qty" disabled />
        </el-form-item>
        <el-form-item label="修正后的实际值（留空表示撤销修正）">
          <el-input v-model="correctValue" placeholder="留空 = 撤销修正" />
        </el-form-item>
        <el-form-item label="修正原因（必填）">
          <el-input v-model="correctReason" type="textarea" :rows="3"
                    placeholder="例如：线下大客户订单未入系统，需人工补录" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="correctDialog = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/sales-forecast', 'correct-actuals')" size="small" type="primary" :loading="correcting" @click="submitCorrect">提交修正</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import { forecastApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const runs = ref<any[]>([])
const runId = ref<number | null>(null)
const results = ref<any[]>([])
const collectSummary = ref<any>(null)
const notice = ref('')
const error = ref('')
const loadingRuns = ref(false)
const collecting = ref(false)
const exporting = ref(false)

const correctDialog = ref(false)
const correctTarget = ref<any>(null)
const correctValue = ref('')
const correctReason = ref('')
const correcting = ref(false)

async function loadRuns() {
  loadingRuns.value = true
  try {
    const res: any = await forecastApi.runs()
    runs.value = res?.data || res || []
    if (!runId.value && runs.value.length) {
      const success = runs.value.find((r: any) => r.status === 'SUCCESS')
      runId.value = (success || runs.value[0]).id
    }
  } catch (e: any) {
    error.value = e?.message || '加载任务失败'
  } finally {
    loadingRuns.value = false
  }
}

async function loadResults() {
  if (!runId.value) return
  error.value = ''
  try {
    const res: any = await forecastApi.runDetail(runId.value)
    const payload = res?.data ?? res
    results.value = payload?.results || []
  } catch (e: any) {
    error.value = e?.message || '加载结果失败'
  }
}

async function collect() {
  if (!runId.value) return
  error.value = ''
  notice.value = ''
  collecting.value = true
  try {
    const res: any = await forecastApi.collectActuals(runId.value)
    collectSummary.value = res?.data ?? res
    notice.value = `采集完成：回填 ${collectSummary.value.updated} 条，未采集到 ${collectSummary.value.missing} 条（保持空值）`
    await loadResults()
  } catch (e: any) {
    error.value = e?.message || '采集失败'
  } finally {
    collecting.value = false
  }
}

async function exportJson() {
  if (!runId.value) return
  exporting.value = true
  error.value = ''
  try {
    const { fileDownload } = await import('@/api')
    await fileDownload(`/sales-forecast/runs/${runId.value}/export.json`,
                      `forecast-run-${runId.value}.json`)
    ElMessage.success('JSON 已导出')
  } catch (e: any) {
    error.value = e?.message || '导出失败'
  } finally {
    exporting.value = false
  }
}

function openCorrect(row: any) {
  correctTarget.value = row
  correctValue.value = row.actual_qty === null || row.actual_qty === undefined
    ? '' : String(row.actual_qty)
  correctReason.value = ''
  correctDialog.value = true
}

async function submitCorrect() {
  if (!correctTarget.value) return
  if (!correctReason.value.trim()) {
    ElMessage.warning('必须填写修正原因')
    return
  }
  correcting.value = true
  try {
    const actual = correctValue.value.trim() === '' ? null : Number(correctValue.value)
    await forecastApi.correctActual(correctTarget.value.result_id, actual, correctReason.value.trim())
    ElMessage.success('已修正实际值')
    correctDialog.value = false
    await loadResults()
  } catch (e: any) {
    ElMessage.error(e?.message || '修正失败')
  } finally {
    correcting.value = false
  }
}

onMounted(async () => {
  await loadRuns()
  await loadResults()
})
</script>
