<template>
  <div class="cb-page">
    <PageHeader
      title="经营总览"
      description="数据全部来自真实业务接口。所有示例业务数据标记为 MOCK，AI 能力在当前部署中使用 MOCK 适配器（顶部状态条实时显示）。"
    >
      <template #actions>
        <el-button @click="load" :loading="loading">
          <el-icon><Refresh /></el-icon><span style="margin-left: 5px">刷新</span>
        </el-button>
        <el-button type="primary" @click="$router.push('/bi/ask')">
          <el-icon><ChatDotRound /></el-icon><span style="margin-left: 5px">智能问数</span>
        </el-button>
      </template>
    </PageHeader>

    <!-- ① 顶部 KPI 卡组 -->
    <div class="cb-grid cols-4 kpi-row">
      <StatTile
        icon="Money"
        label="近 7 天销售额（按币种）"
        :value="salesValue"
        :sub="salesSub"
        hint="来自 orders 表实时聚合，禁止跨币种合并"
      />
      <StatTile
        icon="Tickets"
        label="近 7 天订单数"
        :value="orderCount"
        sub="状态 PAID 的订单"
        hint="订单表按支付状态过滤后的计数"
      />
      <StatTile
        icon="Box"
        label="库存不足 SKU"
        :value="lowStock"
        :sub="lowStockSub"
        :tone="lowStockTone"
        hint="可用库存 on_hand - committed < 安全库存"
      />
      <StatTile
        icon="Stamp"
        label="待审批补货计划"
        :value="pendingPlans"
        :sub="pendingAmountSub"
        :tone="pendingPlans ? 'warning' : 'default'"
        hint="状态为 READY_FOR_REVIEW 的补货计划数量"
      />
    </div>

    <!-- ② 左主图 + 右信息栏 -->
    <div class="cb-split main-row">
      <section class="cb-card">
        <div class="cb-card-head">
          <h3 class="cb-card-title">销售趋势<el-tag size="small" effect="light" type="info">最近 30 天</el-tag></h3>
          <div class="cb-card-extra">
            <span class="seg">
              <button class="seg-btn active" disabled>近 30 天</button>
              <button class="seg-btn" disabled>按币种分列</button>
            </span>
            <el-tooltip content="真实订单聚合，不做跨币种换算" placement="top">
              <el-icon class="info-dot"><InfoFilled /></el-icon>
            </el-tooltip>
          </div>
        </div>
        <div class="cb-card-body">
          <EChart v-if="trendOption" :option="trendOption" :height="302" />
          <EmptyState v-else title="暂无趋势数据" description="订单表中没有最近 30 天的数据" />
        </div>
      </section>

      <div class="cb-rail">
        <RailCard title="快捷问数" more="问数工作台" @more="$router.push('/bi/ask')">
          <div class="ask-box">
            <el-input
              v-model="quickQ"
              placeholder="例如：最近 30 天哪个平台销售额最高？"
              @keyup.enter="askNow"
            />
            <el-button type="primary" @click="askNow">确定</el-button>
          </div>
          <div class="quick-links">
            <div class="cb-quick" @click="$router.push('/replenishment/new')">
              <el-icon><Plus /></el-icon><span>发起补货</span>
            </div>
            <div class="cb-quick" @click="$router.push('/sales-forecast')">
              <el-icon><TrendCharts /></el-icon><span>跑预测</span>
            </div>
            <div class="cb-quick" @click="$router.push('/replenishment/approval')">
              <el-icon><Stamp /></el-icon><span>审批中心</span>
            </div>
          </div>
        </RailCard>

        <RailCard title="消息中心" more="全部" @more="$router.push('/system/tasks')">
          <div class="cb-msg-list">
            <div
              v-for="m in notices"
              :key="m.text"
              class="cb-msg"
              @click="m.to && $router.push(m.to)"
            >
              <i class="bar" :class="m.tone" />
              <span class="cb-msg-text">{{ m.text }}</span>
            </div>
          </div>
        </RailCard>
      </div>
    </div>

    <!-- ③ 底部：明细表 + 占比环图 -->
    <div class="cb-split">
      <section class="cb-card">
        <div class="cb-card-head">
          <div class="tab-head">
            <button class="tab-btn" :class="{ active: bottomTab === 'runs' }" @click="bottomTab = 'runs'">最新预测任务</button>
            <button class="tab-btn" :class="{ active: bottomTab === 'agents' }" @click="bottomTab = 'agents'">Agent 状态</button>
          </div>
          <el-button text size="small" @click="$router.push(bottomTab === 'runs' ? '/sales-forecast/runs' : '/system/agents')">
            查看全部<el-icon style="margin-left: 3px"><ArrowRight /></el-icon>
          </el-button>
        </div>
        <div class="cb-card-body tight">
          <el-table v-if="bottomTab === 'runs'" v-show="runs.length" :data="runs" size="small">
            <el-table-column type="index" label="#" width="52" align="center" />
            <el-table-column prop="id" label="Run" width="78" />
            <el-table-column label="预测周期" width="96" align="center">
              <template #default="{ row }">{{ row.horizon_days }} 天</template>
            </el-table-column>
            <el-table-column label="WAPE" width="96" align="center">
              <template #default="{ row }"><span class="cb-num">{{ row.metrics?.wape ?? '—' }}</span></template>
            </el-table-column>
            <el-table-column prop="model_version" label="模型版本" min-width="110" />
            <el-table-column label="状态" width="106" align="center">
              <template #default="{ row }"><StatusTag :status="row.status" /></template>
            </el-table-column>
          </el-table>

          <template v-if="bottomTab === 'runs' && !runs.length">
            <EmptyState title="还没有预测任务" description="前往销量预测工作台执行首次预测">
              <el-button size="small" type="primary" @click="$router.push('/sales-forecast')">立即预测</el-button>
            </EmptyState>
          </template>

          <el-table v-if="bottomTab === 'agents'" :data="agents" size="small">
            <el-table-column type="index" label="#" width="52" align="center" />
            <el-table-column prop="agent_name" label="Agent" width="180" />
            <el-table-column prop="description" label="职责" show-overflow-tooltip min-width="220" />
            <el-table-column label="Skills" width="86" align="center">
              <template #default="{ row }"><el-tag size="small" effect="light" type="info">{{ row.skills.length }}</el-tag></template>
            </el-table-column>
            <el-table-column label="权限" width="96" align="center">
              <template #default="{ row }">
                <span :class="auth.has(row.required_permission) ? 'ok-text' : 'off-text'">
                  {{ auth.has(row.required_permission) ? '可用' : '无权限' }}
                </span>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </section>

      <RailCard title="平台销售占比" more="驾驶舱" @more="$router.push('/dashboards')">
        <EChart v-if="platformOption" :option="platformOption" :height="214" />
        <EmptyState v-else title="暂无平台数据" description="请检查订单与平台配置" />
        <div v-if="platforms.length" class="legend-note">按币种分列统计，不做汇率折算（无实时汇率源）</div>
      </RailCard>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import RailCard from '@/components/RailCard.vue'
import EChart from '@/components/EChart.vue'
import StatusTag from '@/components/StatusTag.vue'
import EmptyState from '@/components/EmptyState.vue'
import { biApi, contentApi, forecastApi, replenishmentApi, systemApi, taskApi } from '@/api'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const router = useRouter()
const loading = ref(false)
const salesRows = ref<any[]>([])
const orderCount = ref(0)
const lowStockRows = ref<any[]>([])
const pendingPlans = ref(0)
const pendingAmount = ref(0)
const trend = ref<any[]>([])
const platforms = ref<any[]>([])
const agents = ref<any[]>([])
const runs = ref<any[]>([])
const runningTasks = ref(0)
const pendingReviews = ref(0)
const bottomTab = ref<'runs' | 'agents'>('runs')
const quickQ = ref('')

const salesValue = computed(() => {
  if (!salesRows.value.length) return '—'
  return salesRows.value.map((r) => `${r.currency} ${Number(r.sales_amount).toLocaleString()}`).join(' / ')
})
const salesSub = computed(() => (salesRows.value.length ? '按订单币种分列，未跨币种汇总' : '无数据'))
const lowStock = ref(0)
const lowStockSub = computed(() => (lowStock.value ? '可用库存 < 安全库存' : '库存水位正常'))
const lowStockTone = computed(() => (lowStock.value ? 'warning' : 'success') as any)
const pendingAmountSub = computed(() =>
  pendingPlans.value ? `待审金额 ${pendingAmount.value.toLocaleString()}（按计划币种）` : '无待审批计划'
)

const notices = computed(() => {
  const list: { text: string; tone: string; to?: string }[] = []
  if (pendingPlans.value) {
    list.push({ text: `补货计划待审批 ${pendingPlans.value} 条，请尽快处理`, tone: 'warn', to: '/replenishment/approval' })
  }
  if (runningTasks.value) {
    list.push({ text: `异步任务运行中 ${runningTasks.value} 个，可在任务中心查看进度`, tone: '', to: '/system/tasks' })
  }
  if (pendingReviews.value) {
    list.push({ text: `内容待合规审核 ${pendingReviews.value} 条`, tone: 'violet', to: '/content-generation/reviews' })
  }
  if (lowStock.value) {
    list.push({ text: `库存不足 SKU ${lowStock.value} 个，建议发起补货`, tone: 'warn', to: '/replenishment/new' })
  }
  const s = noticesService.value
  if (s) {
    list.push({
      text: s.llm?.is_mock ? `LLM 使用 MOCK 适配器（${s.llm?.provider}）` : `LLM 已连接（${s.llm?.model}）`,
      tone: s.llm?.is_mock ? 'warn' : 'ok',
      to: '/system/service-status'
    })
  }
  if (!list.length) list.push({ text: '暂无待处理事项', tone: 'ok' })
  return list
})

const noticesService = ref<any>(null)

function askNow() {
  const q = quickQ.value.trim()
  router.push({ path: '/bi/ask', query: q ? { q } : undefined })
}

const trendOption = computed(() => {
  if (!trend.value.length) return null
  return {
    grid: { left: 62, right: 24, top: 26, bottom: 34 },
    tooltip: {
      trigger: 'axis',
      backgroundColor: 'rgba(23,35,58,0.92)',
      borderWidth: 0,
      textStyle: { color: '#fff', fontSize: 12 },
      padding: [8, 12]
    },
    xAxis: {
      type: 'category',
      data: trend.value.map((r) => r.d),
      boundaryGap: false,
      axisLine: { lineStyle: { color: '#e8eef9' } },
      axisTick: { show: false },
      axisLabel: { color: '#93a2b8', fontSize: 11 }
    },
    yAxis: {
      type: 'value',
      splitLine: { lineStyle: { color: '#f1f5fb' } },
      axisLabel: {
        color: '#93a2b8', fontSize: 11,
        formatter: (v: number) => (v >= 10000 ? `${(v / 10000).toFixed(0)}万` : String(v))
      }
    },
    series: [{
      type: 'line', smooth: true, showSymbol: false,
      data: trend.value.map((r) => r.sales_amount),
      lineStyle: { color: '#3f7cff', width: 2.6 },
      itemStyle: { color: '#3f7cff' },
      areaStyle: {
        color: {
          type: 'linear', x: 0, y: 0, x2: 0, y2: 1,
          colorStops: [
            { offset: 0, color: 'rgba(63,124,255,0.26)' },
            { offset: 1, color: 'rgba(63,124,255,0.01)' }
          ]
        }
      }
    }]
  }
})

const platformOption = computed(() => {
  if (!platforms.value.length) return null
  const rows = platforms.value
  const labelKey = 'platform' in rows[0] ? 'platform' : 'name'
  const valueKey = 'sales_amount' in rows[0] ? 'sales_amount' : ('value' in rows[0] ? 'value' : 'order_count')
  const colors = ['#3f7cff', '#8b7cf6', '#5cc8a1', '#f2b03d', '#ef7b8a']
  return {
    color: colors,
    tooltip: {
      trigger: 'item',
      backgroundColor: 'rgba(23,35,58,0.92)',
      borderWidth: 0,
      textStyle: { color: '#fff', fontSize: 12 }
    },
    legend: {
      bottom: 0, icon: 'circle', itemWidth: 7, itemHeight: 7,
      textStyle: { color: '#5b6b82', fontSize: 11 }
    },
    series: [{
      type: 'pie',
      radius: ['52%', '74%'],
      center: ['50%', '44%'],
      avoidLabelOverlap: true,
      itemStyle: { borderColor: '#fff', borderWidth: 3 },
      label: { show: false },
      labelLine: { show: false },
      data: rows.map((r: any) => ({ name: r[labelKey], value: Number(r[valueKey]) }))
    }]
  }
})

async function load() {
  loading.value = true
  try {
    const [sales, orders, low, repl, trendRes, platRes, agentRes, runRes, taskRes, reviewRes, statusRes] =
      await Promise.allSettled([
        biApi.ask('最近7天销售额是多少？'),
        biApi.ask('最近7天订单量是多少？'),
        biApi.ask('哪些SKU库存不足？'),
        replenishmentApi.overview(),
        biApi.ask('最近30天销售趋势如何？'),
        biApi.ask('最近30天哪个平台销售额最高？'),
        systemApi.agents(),
        forecastApi.runs(),
        taskApi.list({ status: 'RUNNING', page: 1, page_size: 1 }),
        contentApi.reviews(),
        systemApi.serviceStatus()
      ])
    if (sales.status === 'fulfilled') salesRows.value = sales.value?.rows || []
    if (orders.status === 'fulfilled') orderCount.value = orders.value?.rows?.[0]?.order_count ?? 0
    if (low.status === 'fulfilled') {
      lowStockRows.value = low.value?.rows || []
      lowStock.value = lowStockRows.value.length
    }
    if (repl.status === 'fulfilled') {
      pendingPlans.value = repl.value?.by_status?.READY_FOR_REVIEW || 0
      pendingAmount.value = Number(repl.value?.pending_amount || 0)
    }
    if (trendRes.status === 'fulfilled') trend.value = trendRes.value?.rows || []
    if (platRes.status === 'fulfilled') platforms.value = platRes.value?.rows || []
    if (agentRes.status === 'fulfilled') agents.value = agentRes.value || []
    if (runRes.status === 'fulfilled') runs.value = (runRes.value || []).slice(0, 5)
    if (taskRes.status === 'fulfilled') runningTasks.value = taskRes.value?.total ?? 0
    if (reviewRes.status === 'fulfilled') {
      const rows = reviewRes.value || []
      pendingReviews.value = rows.filter((r: any) => r.status === 'PENDING' || r.decision === 'PENDING').length
    }
    if (statusRes.status === 'fulfilled') noticesService.value = statusRes.value
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.kpi-row { margin-bottom: 16px; }
.main-row { margin-bottom: 16px; }

.info-dot { color: #c3d0e4; cursor: help; font-size: 14px; }
.info-dot:hover { color: var(--cb-primary); }

.seg { display: inline-flex; background: var(--cb-surface-soft); border-radius: 9px; padding: 2px; gap: 2px; }
.seg-btn {
  border: none; background: transparent; font-size: 11.5px; color: var(--cb-text-secondary);
  padding: 4px 10px; border-radius: 7px; cursor: default; font-family: inherit;
}
.seg-btn.active { background: #fff; color: var(--cb-primary); font-weight: 600; box-shadow: var(--cb-shadow-sm); }

.ask-box { display: flex; gap: 8px; margin-bottom: 12px; }
.ask-box :deep(.el-input) { flex: 1; }

.quick-links { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }

.tab-head { display: flex; gap: 6px; }
.tab-btn {
  border: none; background: transparent; font-family: inherit; cursor: pointer;
  font-size: 13.5px; font-weight: 600; color: var(--cb-text-muted); padding: 4px 2px 6px;
  border-bottom: 2px solid transparent;
}
.tab-btn.active { color: var(--cb-text); border-bottom-color: var(--cb-primary); }

.ok-text { color: var(--cb-success); font-size: 12px; font-weight: 550; }
.off-text { color: var(--cb-text-muted); font-size: 12px; }

.legend-note { color: var(--cb-text-muted); font-size: 11px; text-align: center; margin-top: 2px; }

:deep(.el-table__inner-wrapper::before) { display: none; }
</style>
