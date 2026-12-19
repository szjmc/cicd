<template>
  <div class="cb-page">
    <PageHeader title="预测引擎（多算法回测与选型）"
                description="同一份日销量序列并行回测全部可用算法，按 WAPE/MAE/RMSE/Bias + 稳定性 + 成本 + 业务适配综合打分，未显著优于基准时自动回退并记录原因。所有数字来自真实接口。" />

    <div class="cb-grid cols-4">
      <StatTile label="注册算法" :value="String(catalog.total ?? '—')" hint="含可选依赖算法" />
      <StatTile label="当前可执行" :value="String(catalog.available ?? '—')" hint="依赖已安装" />
      <StatTile label="可预测 SKU" :value="String(skus.length)" hint="有日销量事实" />
      <StatTile label="历史覆盖" :value="coverage.span_days ? `${coverage.span_days} 天` : '—'"
                :hint="coverage.first_date ? `${coverage.first_date} → ${coverage.last_date}` : (coverage.note || '—')" />
    </div>

    <div class="cb-grid cols-2" style="margin-top: 12px">
      <section class="cb-card">
        <div class="cb-card-head">
          <h3 class="cb-card-title">发起预测任务</h3>
          <el-tag v-if="taskId" size="small" type="info">Task #{{ taskId }} · {{ taskStatus }}</el-tag>
        </div>
        <div class="cb-card-body">
          <el-form label-width="96px" label-position="left">
            <el-form-item label="SKU">
              <el-select v-model="form.sku_id" filterable placeholder="选择 SKU" style="width: 100%">
                <el-option v-for="s in skus" :key="s.sku_id" :value="s.sku_id"
                           :label="`${s.sku_code || s.sku_id} · ${s.first_date} → ${s.last_date}`" />
              </el-select>
            </el-form-item>
            <el-form-item label="预测周期">
              <el-radio-group v-model="form.horizon_days">
                <el-radio-button :value="7">7 天</el-radio-button>
                <el-radio-button :value="14">14 天</el-radio-button>
                <el-radio-button :value="30">30 天</el-radio-button>
              </el-radio-group>
            </el-form-item>
            <el-form-item label="算法">
              <el-select v-model="form.algorithm" style="width: 100%">
                <el-option value="AUTO" label="AUTO（需求画像路由 + 回测选优）" />
                <el-option v-for="a in catalog.algorithms || []" :key="a.algorithm"
                           :value="a.algorithm" :disabled="!a.available"
                           :label="`${a.algorithm} · ${a.family}${a.available ? '' : '（不可用）'}`" />
              </el-select>
            </el-form-item>
            <el-form-item label="回测折叠">
              <el-input-number v-model="form.folds" :min="2" :max="8" />
            </el-form-item>
            <el-form-item>
              <el-button v-permission="buttonPermissionCode('/sales-forecast/engine', 'run-forecast')" type="primary" :loading="running" @click="launch">提交（后台执行）</el-button>
              <el-button v-permission="buttonPermissionCode('/sales-forecast/engine', 'run-forecast')" :disabled="!taskId" @click="rerun">重跑并比对可复现性</el-button>
            </el-form-item>
          </el-form>
          <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
          <p v-if="reproNote" class="cb-muted" style="margin-top: 8px">{{ reproNote }}</p>
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">需求画像与数据质量</h3></div>
        <div class="cb-card-body">
          <EmptyState v-if="!profile" title="尚未选择 SKU" description="选择 SKU 后展示 ADI / CV² / 趋势与季节强度" />
          <template v-else>
            <div class="kv"><span>画像</span><b>{{ profile.profile.profile }}</b></div>
            <div class="kv"><span>判定依据</span><b class="small">{{ profile.profile.reason }}</b></div>
            <div class="kv"><span>ADI / CV²</span><b>{{ round(profile.profile.adi) }} / {{ round(profile.profile.cv2) }}</b></div>
            <div class="kv"><span>趋势 / 季节强度</span><b>{{ round(profile.profile.trend_strength) }} / {{ round(profile.profile.seasonality_strength) }}</b></div>
            <div class="kv"><span>可用历史</span><b>{{ profile.profile.n_eff }} 天</b></div>
            <div class="kv"><span>缺货 / 异常</span><b>{{ profile.quality.stockout_days }} / {{ profile.quality.outlier_rows }}</b></div>
            <div class="kv"><span>数据版本</span><b class="mono">{{ profile.data_version }}</b></div>
            <el-alert v-if="!profile.modelable" :title="`拒绝建模：${profile.blocking_reason}`"
                      type="warning" :closable="false" show-icon style="margin-top: 8px" />
          </template>
        </div>
      </section>
    </div>

    <section v-if="detail" class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head">
        <h3 class="cb-card-title">回测排名与选型结果</h3>
        <el-tag size="small" :type="detail.task.status === 'SUCCESS' ? 'success' : 'warning'">
          {{ detail.task.status }} · {{ detail.task.duration_ms }} ms
        </el-tag>
      </div>
      <div class="cb-card-body">
        <el-alert :title="detail.selection_reason" type="info" :closable="false" show-icon />
        <p class="cb-muted" style="margin: 6px 0 10px">
          选中算法 <b>{{ detail.task.selected_algorithm }}</b> ·
          数据版本 <span class="mono">{{ detail.task.input_data_version }}</span> ·
          特征版本 <span class="mono">{{ detail.task.feature_version }}</span>
        </p>
        <el-table :data="detail.backtests" size="small" max-height="260">
          <el-table-column prop="rank" label="#" width="50" align="center" />
          <el-table-column prop="algorithm" label="算法" min-width="140" />
          <el-table-column prop="family" label="家族" width="110" />
          <el-table-column label="WAPE" width="90" align="right">
            <template #default="{ row }">{{ pct(row.aggregate?.wape) }}</template>
          </el-table-column>
          <el-table-column label="MAE" width="90" align="right">
            <template #default="{ row }">{{ num(row.aggregate?.mae) }}</template>
          </el-table-column>
          <el-table-column label="Bias" width="90" align="right">
            <template #default="{ row }">{{ pct(row.aggregate?.bias) }}</template>
          </el-table-column>
          <el-table-column label="稳定性" width="90" align="right">
            <template #default="{ row }">{{ num(row.stability_score) }}</template>
          </el-table-column>
          <el-table-column label="成本" width="80" align="right">
            <template #default="{ row }">{{ num(row.cost_score) }}</template>
          </el-table-column>
          <el-table-column label="综合分" width="90" align="right">
            <template #default="{ row }">{{ num(row.final_score) }}</template>
          </el-table-column>
          <el-table-column prop="status" label="状态" width="90" />
        </el-table>
      </div>
    </section>

    <div v-if="detail" class="cb-grid cols-2" style="margin-top: 12px">
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">预测曲线与区间</h3>
          <span class="cb-muted">{{ intervalNote }}</span></div>
        <div class="cb-card-body">
          <EChart v-if="chartOption" :option="chartOption" :height="260" />
          <EmptyState v-else title="暂无预测结果" />
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">模型版本（MinIO 产物）</h3>
          <el-button v-permission="buttonPermissionCode('/sales-forecast/engine', 'train-forecast-model')" size="small" :loading="training" @click="train">
            {{ form.algorithm === 'AUTO' ? '训练（需先指定算法）' : `训练 ${form.algorithm}` }}
          </el-button></div>
        <div class="cb-card-body tight">
          <el-table :data="versions" size="small" max-height="240">
            <el-table-column prop="model_version" label="版本" width="90" />
            <el-table-column prop="algorithm" label="算法" min-width="120" />
            <el-table-column prop="status" label="状态" width="110" />
            <el-table-column label="哈希" min-width="120">
              <template #default="{ row }"><span class="mono">{{ (row.artifact?.hash || '').slice(0, 10) }}…</span></template>
            </el-table-column>
            <el-table-column label="操作" width="150">
              <template #default="{ row }">
                <el-button v-permission="buttonPermissionCode('/sales-forecast/engine', 'publish-forecast-model')" link size="small" @click="publish(row)">发布</el-button>
                <el-button v-permission="buttonPermissionCode('/sales-forecast/engine', 'run-forecast')" link size="small" @click="loadPredict(row)">加载验证</el-button>
              </template>
            </el-table-column>
          </el-table>
          <p v-if="predictNote" class="cb-muted" style="margin: 8px 0 0">{{ predictNote }}</p>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import EChart from '@/components/EChart.vue'
import StatTile from '@/components/StatTile.vue'
import EmptyState from '@/components/EmptyState.vue'
import { ElMessage } from 'element-plus'
import { forecastEngineApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const catalog = ref<any>({ algorithms: [], total: 0, available: 0 })
const skus = ref<any[]>([])
const coverage = ref<any>({})
const profile = ref<any>(null)
const detail = ref<any>(null)
const versions = ref<any[]>([])
const running = ref(false)
const training = ref(false)
const error = ref('')
const reproNote = ref('')
const predictNote = ref('')
const taskId = ref<number | null>(null)
const taskStatus = ref('—')

const form = ref<{ sku_id: number | null; horizon_days: number; algorithm: string; folds: number }>({
  sku_id: null, horizon_days: 7, algorithm: 'AUTO', folds: 4
})

const round = (v: any) => (v === null || v === undefined || v === 'Infinity' ? '—' : Number(v).toFixed(2))
const num = (v: any) => (v === null || v === undefined ? '—' : Number(v).toFixed(3))
const pct = (v: any) => (v === null || v === undefined ? '—' : `${(Number(v) * 100).toFixed(1)}%`)

const intervalNote = computed(() => {
  const rows = detail.value?.results || []
  if (!rows.length) return ''
  const first = rows[0]
  const cov = first.interval_coverage
  const calibrated = cov !== null && cov !== undefined && cov >= 0.7
  return `${first.interval_method}${cov !== null && cov !== undefined ? ` · 实测覆盖率 ${(cov * 100).toFixed(0)}%` : ''}${calibrated ? '' : ' · 未校准'}`
})

const chartOption = computed(() => {
  const rows = detail.value?.results || []
  if (!rows.length) return null
  return {
    grid: { left: 48, right: 16, top: 36, bottom: 30 },
    legend: { top: 0, textStyle: { fontSize: 10.5, color: '#5f6672' } },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: rows.map((r: any) => r.date),
             axisLabel: { fontSize: 10, color: '#8b929e' } },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#eef0f3' } },
             axisLabel: { fontSize: 10, color: '#8b929e' } },
    series: [
      { name: '预测', type: 'line', smooth: true, showSymbol: true,
        data: rows.map((r: any) => r.qty), lineStyle: { width: 2 } },
      { name: '下界', type: 'line', smooth: true, showSymbol: false, lineStyle: { width: 1, type: 'dashed' },
        data: rows.map((r: any) => r.lower) },
      { name: '上界', type: 'line', smooth: true, showSymbol: false, lineStyle: { width: 1, type: 'dashed' },
        data: rows.map((r: any) => r.upper) }
    ]
  }
})

async function loadBase() {
  const [algo, skuData] = await Promise.all([forecastEngineApi.algorithms(), forecastEngineApi.skus()])
  catalog.value = algo
  skus.value = skuData.skus || []
  coverage.value = skuData.coverage || {}
  if (!form.value.sku_id && skus.value.length) form.value.sku_id = skus.value[0].sku_id
}

async function loadProfile() {
  if (!form.value.sku_id) return
  try {
    profile.value = await forecastEngineApi.profile(form.value.sku_id)
    error.value = ''
  } catch (e: any) {
    profile.value = null
    error.value = e?.response?.data?.detail || String(e)
  }
}

async function loadVersions() {
  versions.value = await forecastEngineApi.models()
}

async function poll(id: number) {
  for (let i = 0; i < 120; i += 1) {
    const d = await forecastEngineApi.task(id)
    taskStatus.value = d.task.status
    if (d.task.status === 'SUCCESS' || d.task.status === 'FAILED') {
      detail.value = d
      if (d.task.status === 'FAILED') error.value = d.task.error_message || '预测失败'
      return d
    }
    await new Promise((r) => setTimeout(r, 1500))
  }
  return null
}

async function launch() {
  if (!form.value.sku_id) return
  running.value = true
  error.value = ''
  reproNote.value = ''
  detail.value = null
  try {
    const created = await forecastEngineApi.createTask({
      sku_id: form.value.sku_id, horizon_days: form.value.horizon_days,
      algorithm: form.value.algorithm, folds: form.value.folds
    })
    taskId.value = created.task_id
    taskStatus.value = 'PENDING'
    await poll(created.task_id)
    ElMessage.success('预测完成')
  } catch (e: any) {
    error.value = e?.response?.data?.detail || String(e)
  } finally {
    running.value = false
  }
}

async function rerun() {
  if (!taskId.value) return
  const r = await forecastEngineApi.rerun(taskId.value)
  reproNote.value = r.identical
    ? `可复现性校验通过：重跑任务 #${r.task_id} 的 ${form.value.horizon_days} 天预测与输入数据版本（${r.data_version_after}）完全一致`
    : `可复现性校验失败：重跑结果与原任务不一致（数据版本 ${r.data_version_before} → ${r.data_version_after}），请检查数据是否更新`
}

async function train() {
  if (!form.value.sku_id || form.value.algorithm === 'AUTO') {
    ElMessage.warning('训练模型需明确指定算法（AUTO 仅用于预测任务）')
    return
  }
  training.value = true
  try {
    await forecastEngineApi.train({
      algorithm: form.value.algorithm, sku_id: form.value.sku_id,
      horizon_days: form.value.horizon_days
    })
    await loadVersions()
    ElMessage.success('已训练并登记版本（产物写入 cbh-models）')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || String(e))
  } finally {
    training.value = false
  }
}

async function publish(row: any) {
  await forecastEngineApi.publish(row.id)
  await loadVersions()
  ElMessage.success(`已发布 ${row.model_version}`)
}

async function loadPredict(row: any) {
  try {
    const r = await forecastEngineApi.predict(row.id, form.value.horizon_days)
    predictNote.value = `哈希校验 ${r.verification.hash_match ? '通过' : '失败'} · 特征版本 ${r.verification.feature_version_ok ? '一致' : '不一致'} · 预测 ${r.forecast.mean.length} 天，均值 ${(r.forecast.mean.reduce((a: number, b: number) => a + b, 0) / r.forecast.mean.length).toFixed(2)}`
  } catch (e: any) {
    predictNote.value = `加载被拒绝：${e?.response?.data?.detail || e}`
  }
}

watch(() => form.value.sku_id, loadProfile)
onMounted(async () => {
  await loadBase()
  await loadProfile()
  await loadVersions()
})
</script>

<style scoped>
.kv { display: flex; justify-content: space-between; gap: 12px; padding: 5px 0; border-bottom: 1px dashed #eef0f3; font-size: 12.5px; }
.kv span { color: var(--cb-text-muted); }
.kv b { text-align: right; font-weight: 600; }
.kv b.small { font-weight: 500; max-width: 62%; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; }
</style>
