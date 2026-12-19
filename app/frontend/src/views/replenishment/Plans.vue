<template>
  <div class="cb-page">
    <PageHeader title="补货计划" description="查看计划的计算快照、状态流转事件与 AI 采购说明。所有数量与金额来自提交时的确定性计算快照，事后不会因数据变化而改变。">
      <template #actions>
        <el-select v-model="statusFilter" size="small" style="width: 170px" @change="load" clearable placeholder="全部状态">
          <el-option v-for="s in statuses" :key="s" :label="s" :value="s" />
        </el-select>
        <el-button @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <div class="cb-layout-split">
      <section class="cb-card">
        <div class="cb-card-body tight">
          <el-table :data="plans" size="small" highlight-current-row @row-click="select">
            <el-table-column prop="plan_no" label="计划号" width="150" />
            <el-table-column prop="sku_id" label="SKU" width="60" />
            <el-table-column label="类型" width="80">
              <template #default="{ row }">{{ row.plan_type === 'SMART' ? '智能' : '普通' }}</template>
            </el-table-column>
            <el-table-column prop="suggested_qty" label="数量" width="80" align="right" />
            <el-table-column label="状态" width="120">
              <template #default="{ row }"><StatusTag :status="row.status" /></template>
            </el-table-column>
          </el-table>
          <EmptyState v-if="!plans.length" title="暂无补货计划" description="前往「发起补货」创建计划" />
        </div>
      </section>

      <section v-if="detail" class="detail">
        <div class="cb-card">
          <div class="cb-card-head">
            <h3 class="cb-card-title">{{ detail.plan.plan_no }}</h3>
            <StatusTag :status="detail.plan.status" />
          </div>
          <div class="cb-card-body">
            <el-descriptions :column="3" size="small" border>
              <el-descriptions-item label="SKU">{{ detail.plan.sku_id }}</el-descriptions-item>
              <el-descriptions-item label="补货方式">{{ detail.plan.plan_type }}</el-descriptions-item>
              <el-descriptions-item label="预测来源">{{ detail.plan.forecast_run_id ? `Run #${detail.plan.forecast_run_id}` : '历史代理值' }}</el-descriptions-item>
              <el-descriptions-item label="建议数量">{{ detail.plan.suggested_qty }} 件</el-descriptions-item>
              <el-descriptions-item label="金额">{{ detail.plan.suggested_amount }} {{ detail.plan.currency }}</el-descriptions-item>
              <el-descriptions-item label="幂等键">{{ detail.plan.idempotency_key }}</el-descriptions-item>
            </el-descriptions>

            <div v-if="detail.plan.warnings?.length" style="margin-top: 10px">
              <el-alert v-for="(w, i) in detail.plan.warnings" :key="i" :title="w" type="warning" :closable="false" show-icon style="margin-bottom: 4px" />
            </div>

            <div class="section-sub">计算快照</div>
            <pre class="cb-pre">{{ JSON.stringify(detail.plan.calculation_snapshot, null, 2) }}</pre>

            <div class="section-sub">AI 采购说明（仅文本，不参与计算）</div>
            <div v-if="detail.plan.ai_note" class="cb-hint info">{{ detail.plan.ai_note }}</div>
            <div v-else style="display: flex; gap: 8px; align-items: center">
              <el-button v-permission="buttonPermissionCode('/replenishment', 'use-replenishment-agent')" size="small" @click="genNote">AI 生成采购说明</el-button>
              <span class="cb-muted" style="font-size: 11.5px">AI 不参与数量/金额决策</span>
            </div>

            <div class="section-sub">流转事件</div>
            <el-timeline style="padding-left: 0">
              <el-timeline-item v-for="e in detail.events" :key="e.id" :timestamp="fmt(e.created_at)" placement="top">
                <span class="cb-mono">{{ e.from_status || '—' }} → {{ e.to_status || '—' }}</span>
                <span class="cb-muted" style="margin-left: 8px">{{ e.note }}</span>
              </el-timeline-item>
            </el-timeline>
          </div>
        </div>
      </section>
      <section v-else class="cb-card"><EmptyState title="请选择计划" description="左侧列表选择补货计划查看详情" /></section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import EmptyState from '@/components/EmptyState.vue'
import { replenishmentApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const plans = ref<any[]>([])
const detail = ref<any>(null)
const statusFilter = ref<string | undefined>()
const statuses = ['READY_FOR_REVIEW', 'APPROVED', 'EXECUTING', 'PURCHASE_ORDERED', 'INSPECTED', 'SHIPPED', 'REJECTED']
const fmt = (s: string) => (s ? new Date(s).toLocaleString() : '')

async function load() {
  plans.value = await replenishmentApi.plans(statusFilter.value)
}

async function select(row: any) {
  detail.value = await replenishmentApi.planDetail(row.id)
}

async function genNote() {
  const r = await replenishmentApi.aiNote(detail.value.plan.id)
  ElMessage.success(r.is_mock ? '已生成（MOCK 适配器）' : '已生成')
  detail.value = await replenishmentApi.planDetail(detail.value.plan.id)
}

onMounted(load)
</script>

<style scoped>
.cb-layout-split { display: grid; grid-template-columns: 520px minmax(0, 1fr); gap: 12px; align-items: start; }
.section-sub { font-size: 12px; font-weight: 600; color: var(--cb-text-secondary); margin: 16px 0 6px; }
@media (max-width: 1200px) { .cb-layout-split { grid-template-columns: 1fr; } }
</style>
