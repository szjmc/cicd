<template>
  <div class="cb-page">
    <PageHeader
      title="多运输路线方案对比"
      description="海运 / 空运 / 铁路 / 卡航 / 公路的成本、时效与缺货风险对比。成本与提前期只来自真实采购成本卡；没有真实成本卡的路线不会参与择优，也不会用参考值冒充。"
    >
      <template #actions>
        <el-button size="small" @click="loadCostCards" :loading="loadingCards">刷新成本卡</el-button>
      </template>
    </PageHeader>

    <el-alert type="info" :closable="false" show-icon style="margin-bottom: 12px">
      <template #title>
        一条成本卡 = 一种运输路线。请先在「成本卡」中为每条路线录入真实的单位成本与提前期，否则该路线不会被纳入对比。
      </template>
    </el-alert>

    <div class="cb-grid cols-2">
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">对比条件</h3></div>
        <div class="cb-card-body">
          <el-form label-position="top">
            <el-form-item label="SKU">
              <el-select v-model="form.sku_id" filterable style="width: 100%" placeholder="选择 SKU">
                <el-option v-for="s in skus" :key="s.id" :label="`${s.sku_code} (#${s.id})`" :value="s.id" />
              </el-select>
            </el-form-item>
            <el-form-item label="补货数量（留空则按公式自动计算）">
              <el-input v-model="form.qty" placeholder="留空 = 按确定性公式计算；补货量为 0 时不做路线推荐" />
            </el-form-item>
            <el-form-item label="安全库存天数">
              <el-input-number v-model="form.safety_days" :min="0" :max="180" />
            </el-form-item>
            <el-form-item label="预测任务（可选）">
              <el-select v-model="form.forecast_run_id" clearable filterable style="width: 100%"
                         placeholder="留空 = 使用最近一次成功预测 / 历史均值">
                <el-option v-for="t in forecastRuns" :key="t.id"
                           :label="`任务 #${t.id} · ${t.horizon_days} 天`" :value="t.id" />
              </el-select>
            </el-form-item>
          </el-form>
          <el-button v-permission="buttonPermissionCode('/replenishment', 'run-replenishment')" type="primary" :loading="loading" :disabled="!form.sku_id" @click="compare">
            开始对比
          </el-button>
          <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon style="margin-top: 10px" />
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head">
          <h3 class="cb-card-title">真实成本卡</h3>
          <span class="cb-muted">运输方式为空的成本卡不参与路线对比</span>
        </div>
        <div class="cb-card-body tight">
          <el-table :data="costCards" size="small" v-loading="loadingCards" empty-text="暂无成本卡">
            <el-table-column prop="sku_id" label="SKU" width="60" />
            <el-table-column prop="supplier_name" label="供应商" min-width="110" show-overflow-tooltip />
            <el-table-column prop="transport_mode" label="路线" width="80">
              <template #default="{ row }">
                <el-tag v-if="row.transport_mode" size="small" type="info">{{ row.transport_mode }}</el-tag>
                <span v-else class="cb-muted">未指定</span>
              </template>
            </el-table-column>
            <el-table-column prop="lead_time_days" label="提前期" width="80" align="right" />
            <el-table-column label="物流/件" width="95" align="right">
              <template #default="{ row }">
                {{ row.logistics_cost_per_unit }} {{ row.currency }}
              </template>
            </el-table-column>
            <el-table-column prop="data_source" label="来源" width="85">
              <template #default="{ row }">
                <el-tag size="small" :type="row.data_source === 'MOCK' ? 'warning' : 'info'">
                  {{ row.data_source === 'MOCK' ? '演示' : (row.data_source || 'IMPORT') }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </section>
    </div>

    <section v-if="result" class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head">
        <h3 class="cb-card-title">路线对比结果</h3>
        <StatusTag v-if="result.verdict" status="SUCCESS"
                   :label="`推荐：${result.verdict.recommended_mode_name}`" />
      </div>
      <div class="cb-card-body">
        <div class="cb-hint info" style="margin-bottom: 10px">
          SKU {{ result.sku_code }} · 补货 {{ result.qty }} 件 · 日均需求 {{ result.daily_demand }}
          · 真实成本卡 {{ result.cost_card_count }} 张
        </div>

        <el-alert v-if="!result.verdict" type="warning" :closable="false" show-icon style="margin-bottom: 10px">
          <template #title>{{ result.notice || '没有可用于择优的路线（缺少真实成本卡或需求数据），不做推荐。' }}</template>
        </el-alert>
        <div v-if="result.verdict" class="cb-hint info" style="margin-bottom: 10px">
          推荐结论：{{ result.verdict.reason }}
        </div>

        <el-table :data="result.options" size="small">
          <el-table-column prop="mode_name" label="路线" width="90" />
          <el-table-column prop="lead_time_days" label="提前期(天)" width="90" align="right" />
          <el-table-column label="单件成本" width="110" align="right">
            <template #default="{ row }">
              <span v-if="row.has_real_cost">{{ row.cost_per_unit }} {{ row.currency }}</span>
              <span v-else class="cb-muted">无真实成本</span>
            </template>
          </el-table-column>
          <el-table-column label="缺货概率" width="100" align="right">
            <template #default="{ row }">
              <span v-if="row.stockout_probability !== null">
                {{ (row.stockout_probability * 100).toFixed(1) }}%
              </span>
              <span v-else class="cb-muted">—</span>
            </template>
          </el-table-column>
          <el-table-column label="风险" width="80" align="center">
            <template #default="{ row }">
              <el-tag size="small"
                      :type="row.risk_level === 'HIGH' ? 'danger' : row.risk_level === 'MEDIUM' ? 'warning' : 'success'">
                {{ row.risk_level }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="来源" width="90" align="center">
            <template #default="{ row }">
              <el-tag v-if="row.data_source === 'MOCK'" size="small" type="warning">演示</el-tag>
              <el-tag v-else-if="row.data_source === 'NONE'" size="small" type="info">无</el-tag>
              <el-tag v-else size="small" type="success">{{ row.data_source }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column type="expand" width="40">
            <template #default="{ row }">
              <dl class="cb-kv route-detail">
                <dt>运输总额</dt>
                <dd>{{ row.has_real_cost ? `${row.transport_amount} ${row.currency}` : '—' }}</dd>
                <dt>到货覆盖天数</dt>
                <dd>{{ row.coverage_days }}</dd>
                <dt>预计可售日</dt>
                <dd>到货后第 {{ row.arrives_in_stock_days }} 天</dd>
                <dt>供应商</dt>
                <dd>{{ row.supplier_name || '—' }}</dd>
                <dt>说明</dt>
                <dd>{{ (row.notes || []).join('；') || '—' }}</dd>
              </dl>
            </template>
          </el-table-column>
        </el-table>
        <div class="cb-muted" style="margin-top: 8px">
          点击行首箭头查看运输总额、覆盖天数与说明等明细。
        </div>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import { commerceApi, forecastApi, replenishmentApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const skus = ref<any[]>([])
const costCards = ref<any[]>([])
const forecastRuns = ref<any[]>([])
const result = ref<any>(null)
const error = ref('')
const loading = ref(false)
const loadingCards = ref(false)

const form = reactive<any>({ sku_id: null, qty: '', safety_days: 7, forecast_run_id: null })

async function loadCostCards() {
  loadingCards.value = true
  try {
    costCards.value = await replenishmentApi.costCards()
  } catch {
    costCards.value = []
  } finally {
    loadingCards.value = false
  }
}

async function loadSkus() {
  try {
    const res: any = await commerceApi.skus()
    skus.value = res?.data || res || []
  } catch {
    skus.value = []
  }
}

async function loadForecastRuns() {
  try {
    const res: any = await forecastApi.runs()
    forecastRuns.value = res?.data || res || []
  } catch {
    forecastRuns.value = []
  }
}

async function compare() {
  error.value = ''
  result.value = null
  loading.value = true
  try {
    const body: any = { sku_id: form.sku_id, safety_days: form.safety_days }
    if (form.qty !== '' && form.qty !== null) body.qty = Number(form.qty)
    if (form.forecast_run_id) body.forecast_run_id = form.forecast_run_id
    const res: any = await replenishmentApi.routeComparison(body)
    result.value = res?.data ?? res
  } catch (e: any) {
    error.value = e?.message || '对比失败'
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  await Promise.all([loadSkus(), loadCostCards(), loadForecastRuns()])
})
</script>

<style scoped>
.route-detail { margin: 0; display: grid; grid-template-columns: 96px 1fr; gap: 4px 10px; font-size: 12px; }
.route-detail dt { color: var(--cb-text-muted); }
.route-detail dd { margin: 0; }
</style>
