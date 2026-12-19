<template>
  <div class="cb-page">
    <PageHeader title="审批中心" description="必须由非提交人审批（职责分离）。审批通过仅代表计划被批准，不代表已向供应商下单——下单、验收、发货需在采购履约中单独记录凭证。">
      <template #actions><el-button @click="load" :loading="loading">刷新</el-button></template>
    </PageHeader>

    <div class="cb-hint info" style="margin-bottom: 12px">
      当前登录：{{ auth.displayName }}。审批自己提交的计划会被系统拒绝。
    </div>

    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">待审批（{{ pending.length }}）</h3></div>
      <div class="cb-card-body tight">
        <el-table :data="pending" size="small">
          <el-table-column prop="plan_no" label="计划号" width="180" />
          <el-table-column prop="sku_id" label="SKU" width="70" />
          <el-table-column label="类型" width="100">
            <template #default="{ row }">{{ row.plan_type === 'SMART' ? '智能补货' : '普通补货' }}</template>
          </el-table-column>
          <el-table-column prop="suggested_qty" label="建议数量" width="100" align="right" />
          <el-table-column label="金额" width="130" align="right">
            <template #default="{ row }">{{ row.suggested_amount }} {{ row.currency }}</template>
          </el-table-column>
          <el-table-column label="提交人" width="100">
            <template #default="{ row }">#{{ row.submitted_by ?? '—' }}</template>
          </el-table-column>
          <el-table-column label="警告" min-width="160">
            <template #default="{ row }">
              <el-tag v-if="row.warnings?.length" size="small" type="warning">{{ row.warnings.length }} 条</el-tag>
              <span v-else class="cb-muted">—</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="150" align="right">
            <template #default="{ row }">
              <el-button v-permission="buttonPermissionCode('/replenishment/approval', 'decide-replenishment')" size="small" type="success" text :disabled="row.submitted_by === auth.user?.id" @click="decide(row, true)">通过</el-button>
              <el-button v-permission="buttonPermissionCode('/replenishment/approval', 'decide-replenishment')" size="small" type="danger" text :disabled="row.submitted_by === auth.user?.id" @click="decide(row, false)">驳回</el-button>
            </template>
          </el-table-column>
        </el-table>
        <EmptyState v-if="!pending.length" title="没有待审批计划" description="所有补货计划都已处理" />
      </div>
    </section>

    <section class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head"><h3 class="cb-card-title">已处理</h3></div>
      <div class="cb-card-body tight">
        <el-table :data="processed" size="small">
          <el-table-column prop="plan_no" label="计划号" width="180" />
          <el-table-column prop="suggested_qty" label="数量" width="90" align="right" />
          <el-table-column label="金额" width="130" align="right">
            <template #default="{ row }">{{ row.suggested_amount }} {{ row.currency }}</template>
          </el-table-column>
          <el-table-column label="审批人" width="90">
            <template #default="{ row }">#{{ row.approved_by ?? '—' }}</template>
          </el-table-column>
          <el-table-column prop="status" label="状态" width="150">
            <template #default="{ row }"><StatusTag :status="row.status" /></template>
          </el-table-column>
          <el-table-column prop="rejection_reason" label="驳回原因" min-width="160" show-overflow-tooltip />
        </el-table>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import EmptyState from '@/components/EmptyState.vue'
import { replenishmentApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { buttonPermissionCode } from '@/router/menu'

const auth = useAuthStore()
const pending = ref<any[]>([])
const processed = ref<any[]>([])
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    const all = await replenishmentApi.plans()
    pending.value = all.filter((p) => p.status === 'READY_FOR_REVIEW')
    processed.value = all.filter((p) => p.status !== 'READY_FOR_REVIEW')
  } finally {
    loading.value = false
  }
}

async function decide(row: any, approve: boolean) {
  try {
    const { value } = await ElMessageBox.prompt(
      `${approve ? '批准' : '驳回'}计划 ${row.plan_no}（${row.suggested_qty} 件 / ${row.suggested_amount} ${row.currency}）`,
      approve ? '审批通过' : '审批驳回',
      { inputPlaceholder: '审批意见', confirmButtonText: '确认', cancelButtonText: '取消' }
    )
    await replenishmentApi.approve(row.id, approve, value || '')
    ElMessage.success(approve ? '已批准（下一步：执行采购）' : '已驳回')
    await load()
  } catch (e: any) {
    /* cancelled or interceptor error */
  }
}

onMounted(load)
</script>
