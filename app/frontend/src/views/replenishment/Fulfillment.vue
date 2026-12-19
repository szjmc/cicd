<template>
  <div class="cb-page">
    <PageHeader title="采购履约" description="按状态推进：APPROVED → EXECUTING → PURCHASE_ORDERED（需凭证）→ INSPECTED（验收数量）→ SHIPPED（需物流凭证）。库存变化由独立同步机制完成。">
      <template #actions><el-button @click="load" :loading="loading">刷新</el-button></template>
    </PageHeader>

    <el-tabs v-model="tab" class="fulfil-tabs">
      <el-tab-pane label="待履约计划" name="plans">
        <section class="cb-card">
          <div class="cb-card-body tight">
            <el-table :data="activePlans" size="small">
              <el-table-column prop="plan_no" label="计划号" width="180" />
              <el-table-column prop="suggested_qty" label="数量" width="90" align="right" />
              <el-table-column label="金额" width="130" align="right">
                <template #default="{ row }">{{ row.suggested_amount }} {{ row.currency }}</template>
              </el-table-column>
              <el-table-column prop="status" label="状态" width="150">
                <template #default="{ row }"><StatusTag :status="row.status" /></template>
              </el-table-column>
              <el-table-column label="可执行动作" min-width="360">
                <template #default="{ row }">
                  <el-button v-if="row.status === 'APPROVED'" v-permission="buttonPermissionCode('/replenishment', 'fulfill-replenishment')" size="small" @click="doTransition(row, 'EXECUTING')">开始执行</el-button>
                  <el-button v-if="row.status === 'EXECUTING'" v-permission="buttonPermissionCode('/replenishment', 'fulfill-replenishment')" size="small" type="primary" @click="purchaseDialog(row)">标记已下单</el-button>
                  <el-button v-if="row.status === 'PURCHASE_ORDERED'" v-permission="buttonPermissionCode('/replenishment', 'fulfill-replenishment')" size="small" type="primary" @click="inspectDialog(row)">到货验收</el-button>
                  <el-button v-if="row.status === 'INSPECTED'" v-permission="buttonPermissionCode('/replenishment', 'fulfill-replenishment')" size="small" type="primary" @click="shipDialog(row)">登记发货</el-button>
                  <span v-if="row.status === 'SHIPPED'" class="cb-muted">已完成履约</span>
                </template>
              </el-table-column>
            </el-table>
            <EmptyState v-if="!activePlans.length" title="没有待履约计划" description="先在审批中心通过补货计划" />
          </div>
        </section>
      </el-tab-pane>

      <el-tab-pane label="采购单" name="po">
        <section class="cb-card">
          <div class="cb-card-body tight">
            <el-table :data="purchaseOrders" size="small">
              <el-table-column prop="po_no" label="采购单号" width="180" />
              <el-table-column prop="supplier_name" label="供应商" min-width="140" />
              <el-table-column prop="quantity" label="数量" width="90" align="right" />
              <el-table-column label="金额" width="130" align="right">
                <template #default="{ row }">{{ row.total_amount }} {{ row.currency }}</template>
              </el-table-column>
              <el-table-column prop="status" label="状态" width="110" />
              <el-table-column label="凭证" width="120">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.evidence_url ? 'success' : 'info'">{{ row.evidence_url ? '已附' : '无' }}</el-tag>
                </template>
              </el-table-column>
            </el-table>
            <EmptyState v-if="!purchaseOrders.length" title="暂无采购单" description="标记已下单后自动生成采购单" />
          </div>
        </section>
      </el-tab-pane>

      <el-tab-pane label="物流跟踪" name="ship">
        <section class="cb-card">
          <div class="cb-card-body tight">
            <el-table :data="shipments" size="small">
              <el-table-column prop="po_id" label="采购单" width="90" />
              <el-table-column prop="tracking_no" label="运单号" width="150" />
              <el-table-column prop="carrier" label="承运商" width="110" />
              <el-table-column prop="status" label="状态" width="110" />
              <el-table-column prop="shipped_at" label="发货时间" width="180">
                <template #default="{ row }">{{ row.shipped_at ? new Date(row.shipped_at).toLocaleString() : '—' }}</template>
              </el-table-column>
              <el-table-column label="凭证" width="120">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.evidence_url ? 'success' : 'info'">{{ row.evidence_url ? '已附' : '无' }}</el-tag>
                </template>
              </el-table-column>
            </el-table>
            <EmptyState v-if="!shipments.length" title="暂无物流记录" description="登记发货后显示跟踪信息" />
          </div>
        </section>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="dialog.visible" :title="dialog.title" width="460px">
      <el-form label-position="top">
        <el-form-item v-if="dialog.kind === 'purchase'" label="采购凭证 URL / 编号（必填）">
          <el-input v-model="dialog.evidence" placeholder="/uploads/po-2026-001.pdf" />
        </el-form-item>
        <template v-if="dialog.kind === 'inspect'">
          <el-form-item label="合格数量"><el-input-number v-model="dialog.passed" :min="0" /></el-form-item>
          <el-form-item label="不合格数量"><el-input-number v-model="dialog.failed" :min="0" /></el-form-item>
          <el-form-item label="验收凭证（可选）"><el-input v-model="dialog.evidence" /></el-form-item>
        </template>
        <template v-if="dialog.kind === 'ship'">
          <el-form-item label="运单号"><el-input v-model="dialog.tracking" /></el-form-item>
          <el-form-item label="承运商"><el-input v-model="dialog.carrier" /></el-form-item>
          <el-form-item label="物流凭证（必填）"><el-input v-model="dialog.evidence" /></el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="dialog.visible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/replenishment', 'fulfill-replenishment')" type="primary" @click="confirm">确认</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import EmptyState from '@/components/EmptyState.vue'
import { replenishmentApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const tab = ref('plans')
const plans = ref<any[]>([])
const purchaseOrders = ref<any[]>([])
const shipments = ref<any[]>([])
const loading = ref(false)

const dialog = reactive({
  visible: false, kind: '' as '' | 'purchase' | 'inspect' | 'ship', title: '',
  planId: 0, evidence: '', passed: 0, failed: 0, tracking: '', carrier: ''
})

const activePlans = computed(() => plans.value.filter((p) => ['APPROVED', 'EXECUTING', 'PURCHASE_ORDERED', 'INSPECTED'].includes(p.status)))

async function load() {
  loading.value = true
  try {
    const [p, po, s] = await Promise.all([
      replenishmentApi.plans(), replenishmentApi.purchaseOrders(), replenishmentApi.shipments()
    ])
    plans.value = p
    purchaseOrders.value = po
    shipments.value = s
  } finally {
    loading.value = false
  }
}

async function doTransition(row: any, target: string) {
  await replenishmentApi.transition(row.id, target, '')
  ElMessage.success(`已流转到 ${target}`)
  await load()
}

function purchaseDialog(row: any) {
  Object.assign(dialog, { visible: true, kind: 'purchase', title: `标记已下单 · ${row.plan_no}`, planId: row.id, evidence: '' })
}
function inspectDialog(row: any) {
  Object.assign(dialog, { visible: true, kind: 'inspect', title: `到货验收 · ${row.plan_no}`, planId: row.id, passed: row.suggested_qty, failed: 0, evidence: '' })
}
function shipDialog(row: any) {
  Object.assign(dialog, { visible: true, kind: 'ship', title: `登记发货 · ${row.plan_no}`, planId: row.id, tracking: '', carrier: '', evidence: '' })
}

async function confirm() {
  try {
    if (dialog.kind === 'purchase') {
      if (!dialog.evidence) return ElMessage.warning('必须提供采购凭证')
      await replenishmentApi.transition(dialog.planId, 'PURCHASE_ORDERED', '', dialog.evidence)
    } else if (dialog.kind === 'inspect') {
      await replenishmentApi.inspect(dialog.planId, { passed_qty: dialog.passed, failed_qty: dialog.failed, evidence_url: dialog.evidence || undefined })
    } else if (dialog.kind === 'ship') {
      if (!dialog.evidence) return ElMessage.warning('必须提供物流凭证')
      await replenishmentApi.ship(dialog.planId, { tracking_no: dialog.tracking, carrier: dialog.carrier, evidence_url: dialog.evidence })
    }
    ElMessage.success('操作成功')
    dialog.visible = false
    await load()
  } catch {
    /* interceptor */
  }
}

onMounted(load)
</script>

<style scoped>
.fulfil-tabs { margin-top: -4px; }
</style>
