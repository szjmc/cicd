<template>
  <div class="cb-page">
    <PageHeader
      title="指标数据"
      description="选指标 + 时间范围，直接走 BI 真实查询链路取数（只读 SQL + 组织隔离 + 表白名单 + 查询审计），不用前端拼数、不缓存假值。"
    >
      <template #actions>
        <el-select v-model="days" size="default" style="width: 130px" @change="run">
          <el-option :value="7" label="最近 7 天" />
          <el-option :value="30" label="最近 30 天" />
          <el-option :value="90" label="最近 90 天" />
        </el-select>
        <el-button type="primary" :loading="loading" :disabled="!current" @click="run">
          <el-icon><Search /></el-icon><span style="margin-left: 5px">查询</span>
        </el-button>
      </template>
    </PageHeader>

    <div class="cb-split">
      <section class="cb-card">
        <div class="cb-card-head">
          <h3 class="cb-card-title">{{ current ? `${current.metric_name} · 最近 ${days} 天` : '查询结果' }}</h3>
          <div class="cb-card-extra">
            <el-tag v-if="payload" size="small" effect="light" type="info">{{ payload.result?.row_count ?? 0 }} 行</el-tag>
            <el-tag v-if="payload" size="small" effect="light">{{ payload.result?.intent?.intent }}</el-tag>
          </div>
        </div>
        <div class="cb-card-body">
          <template v-if="payload">
            <div v-if="payload.result?.answer" class="cb-hint info" style="margin-bottom: 12px">
              {{ payload.result.answer }}
            </div>
            <div class="meta-row">
              <span class="meta-item"><b>口径</b>{{ payload.formula || '—' }}</span>
              <span class="meta-item"><b>单位</b>{{ payload.unit || '—' }}</span>
            </div>
            <div class="meta-row">
              <span class="meta-item"><b>实际执行的问题</b>{{ payload.question }}</span>
            </div>
            <div class="meta-row">
              <span class="meta-item"><b>时间范围</b>{{ payload.result?.parsed?.time_range?.label || '—' }}</span>
              <span class="meta-item"><b>生成 SQL</b><span class="cb-mono sql">{{ payload.result?.sql || '—' }}</span></span>
            </div>
            <EChart v-if="chartOption" :option="chartOption" :height="240" style="margin: 12px 0" />
            <el-table v-if="payload.result?.rows?.length" :data="payload.result.rows" size="small" max-height="320">
              <el-table-column
                v-for="c in payload.result.columns" :key="c" :prop="c" :label="c"
                min-width="120" show-overflow-tooltip
              />
            </el-table>
            <EmptyState v-else title="查询结果为空" description="数据库中没有符合条件的数据，系统不会编造数值" />
          </template>
          <EmptyState v-else title="选择左侧指标开始查询" description="结果直接来自数据库聚合" />
        </div>
      </section>

      <div class="cb-rail">
        <RailCard title="指标" more="指标管理" @more="$router.push('/system/metrics')">
          <div class="metric-list">
            <div
              v-for="m in metrics" :key="m.metric_code"
              class="metric-row" :class="{ active: current?.metric_code === m.metric_code }"
              @click="pick(m)"
            >
              <div class="metric-main">
                <span class="metric-name">{{ m.metric_name }}</span>
                <span class="metric-code cb-mono">{{ m.metric_code }}</span>
              </div>
              <span class="metric-unit">{{ m.unit }}</span>
            </div>
          </div>
        </RailCard>

        <RailCard title="取数规则">
          <ul class="note-list">
            <li>只允许 SELECT，禁止 DDL/DML。</li>
            <li>自动附加 <span class="cb-mono">org_id</span> 隔离条件。</li>
            <li>表名必须命中白名单（orders / order_items / inventory_positions 等）。</li>
            <li>每次查询写入「查询追踪」，可在 M3 的查询追踪页复核 SQL。</li>
          </ul>
        </RailCard>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import RailCard from '@/components/RailCard.vue'
import EChart from '@/components/EChart.vue'
import EmptyState from '@/components/EmptyState.vue'
import { biApi } from '@/api'

const route = useRoute()
const loading = ref(false)
const metrics = ref<any[]>([])
const current = ref<any>(null)
const days = ref(30)
const payload = ref<any>(null)

const chartOption = computed(() => {
  const r = payload.value?.result
  if (!r?.rows?.length) return null
  const first = r.rows[0]
  const labelKey = ['d', 'date', 'platform', 'product', 'sku', 'name'].find((k) => k in first)
  const valueKey = ['sales_amount', 'order_count', 'units_sold', 'value', 'available', 'gross_profit', 'qty']
    .find((k) => k in first)
  if (!labelKey || !valueKey) return null
  return {
    grid: { left: 64, right: 24, top: 24, bottom: 40 },
    tooltip: { trigger: 'axis' },
    xAxis: {
      type: 'category', data: r.rows.map((x: any) => x[labelKey]),
      axisLabel: { color: '#93a2b8', fontSize: 11 },
      axisLine: { lineStyle: { color: '#e8eef9' } }
    },
    yAxis: {
      type: 'value', splitLine: { lineStyle: { color: '#f1f5fb' } },
      axisLabel: { color: '#93a2b8', fontSize: 11 }
    },
    series: [{
      type: 'bar', barMaxWidth: 26,
      data: r.rows.map((x: any) => x[valueKey]),
      itemStyle: { color: '#3f7cff', borderRadius: [4, 4, 0, 0] }
    }]
  }
})

function pick(m: any) {
  current.value = m
  run()
}

async function run() {
  if (!current.value) return
  loading.value = true
  try {
    payload.value = await biApi.metricData(current.value.metric_code, days.value)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '查询失败')
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  metrics.value = (await biApi.metrics()) || []
  const code = typeof route.query.code === 'string' ? route.query.code : ''
  const target = metrics.value.find((m) => m.metric_code === code) || metrics.value[0]
  if (target) pick(target)
})
</script>

<style scoped>
.meta-row { display: flex; flex-wrap: wrap; gap: 18px; font-size: 12px; color: var(--cb-text-secondary); margin-bottom: 6px; }
.meta-item b { color: var(--cb-text-muted); font-weight: 500; margin-right: 6px; }
.sql { color: var(--cb-text-secondary); word-break: break-all; }
.metric-list { display: flex; flex-direction: column; gap: 6px; }
.metric-row {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  padding: 9px 11px; border-radius: var(--cb-radius-sm); border: 1px solid transparent;
  background: var(--cb-surface-soft); cursor: pointer;
}
.metric-row:hover { border-color: #cbdcff; }
.metric-row.active { background: var(--cb-primary-soft); border-color: #cbdcff; }
.metric-main { display: flex; flex-direction: column; min-width: 0; }
.metric-name { font-size: 12.5px; font-weight: 600; }
.metric-code { font-size: 10.5px; color: var(--cb-text-muted); }
.metric-unit { font-size: 11px; color: var(--cb-text-muted); }
.note-list { margin: 0; padding-left: 16px; font-size: 12px; line-height: 1.85; color: var(--cb-text-secondary); }
</style>
