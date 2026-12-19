<template>
  <div class="cb-page">
    <PageHeader title="补货总览" description="智能补货必须读取已保存的成功销量预测；普通补货可使用历史日均销量代理值并标记警告。数量与金额由确定性程序计算，AI 仅生成说明文本。">
      <template #actions>
        <el-button v-permission="buttonPermissionCode('/replenishment', 'run-replenishment')" @click="$router.push('/replenishment/new')" type="primary">发起补货</el-button>
      </template>
    </PageHeader>

    <div class="cb-grid cols-4" style="margin-bottom: 12px">
      <StatTile label="待审批计划" :value="overview.by_status?.READY_FOR_REVIEW ?? 0" tone="warning" sub="需第二人审批" />
      <StatTile label="已审批待执行" :value="overview.by_status?.APPROVED ?? 0" sub="审批≠已下单" />
      <StatTile label="待审金额" :value="`${Number(overview.pending_amount || 0).toLocaleString()}`" sub="按计划币种，未跨币种合并" />
      <StatTile label="可用预测" :value="overview.forecast_available ? `Run #${overview.latest_forecast_run_id}` : '无'"
                :tone="overview.forecast_available ? 'success' : 'danger'"
                :sub="overview.forecast_available ? '智能补货可用' : '请先执行销量预测'" />
    </div>

    <div class="cb-grid cols-2">
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">补货状态分布</h3></div>
        <div class="cb-card-body">
          <EChart v-if="statusOption" :option="statusOption" :height="240" />
          <EmptyState v-else title="暂无补货计划" description="发起第一个补货计划后展示状态分布" />
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">状态流转说明</h3></div>
        <div class="cb-card-body">
          <div class="flow">
            <div v-for="(s, i) in flow" :key="s" class="flow-step">
              <span class="flow-index">{{ i + 1 }}</span>
              <span class="flow-label">{{ s }}</span>
            </div>
          </div>
          <div class="cb-hint" style="margin-top: 14px">REJECTED 为终态分支。真实采购、验收、发货均需保存凭证；库存变化由独立同步机制完成。</div>
          <div class="cb-hint info" style="margin-top: 8px">审批人与提交人必须分离，系统会拒绝审批自己提交的计划。</div>
        </div>
      </section>
    </div>

    <section class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head"><h3 class="cb-card-title">待审批计划</h3>
        <el-button text size="small" @click="$router.push('/replenishment/approval')">前往审批中心</el-button></div>
      <div class="cb-card-body tight">
        <el-table :data="pending" size="small">
          <el-table-column prop="plan_no" label="计划号" width="180" />
          <el-table-column prop="sku_id" label="SKU" width="80" />
          <el-table-column prop="plan_type" label="类型" width="100">
            <template #default="{ row }">{{ row.plan_type === 'SMART' ? '智能补货' : '普通补货' }}</template>
          </el-table-column>
          <el-table-column prop="suggested_qty" label="建议数量" width="110" align="right" />
          <el-table-column label="金额" width="130" align="right">
            <template #default="{ row }">{{ row.suggested_amount }} {{ row.currency }}</template>
          </el-table-column>
          <el-table-column label="预测来源" width="120">
            <template #default="{ row }">{{ row.forecast_run_id ? `Run #${row.forecast_run_id}` : '历史代理' }}</template>
          </el-table-column>
          <el-table-column prop="status" label="状态" width="140">
            <template #default="{ row }"><StatusTag :status="row.status" /></template>
          </el-table-column>
        </el-table>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import EChart from '@/components/EChart.vue'
import StatusTag from '@/components/StatusTag.vue'
import EmptyState from '@/components/EmptyState.vue'
import { replenishmentApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const overview = ref<any>({})
const pending = ref<any[]>([])
const flow = ['READY_FOR_REVIEW', 'APPROVED', 'EXECUTING', 'PURCHASE_ORDERED', 'INSPECTED', 'SHIPPED']

const statusOption = computed(() => {
  const by = overview.value?.by_status || {}
  const entries = Object.entries(by)
  if (!entries.length) return null
  return {
    grid: { left: 80, right: 24, top: 16, bottom: 24 },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'value', splitLine: { lineStyle: { color: '#eef0f3' } }, axisLabel: { color: '#8b929e', fontSize: 10.5 } },
    yAxis: { type: 'category', data: entries.map(([k]) => k), axisLabel: { color: '#8b929e', fontSize: 10.5 } },
    series: [{ type: 'bar', barWidth: 16, data: entries.map(([, v]) => v), itemStyle: { color: '#3b5bdb', borderRadius: [0, 3, 3, 0] } }]
  }
})

async function load() {
  const [o, p] = await Promise.all([replenishmentApi.overview(), replenishmentApi.plans('READY_FOR_REVIEW')])
  overview.value = o
  pending.value = p
}

onMounted(load)
</script>

<style scoped>
.flow { display: flex; flex-direction: column; gap: 8px; }
.flow-step { display: flex; align-items: center; gap: 10px; }
.flow-index {
  width: 20px; height: 20px; border-radius: 50%; background: var(--cb-primary-soft); color: var(--cb-primary);
  display: flex; align-items: center; justify-content: center; font-size: 11px; font-weight: 600;
}
.flow-label { font-size: 12px; font-family: monospace; letter-spacing: 0.2px; }
</style>
