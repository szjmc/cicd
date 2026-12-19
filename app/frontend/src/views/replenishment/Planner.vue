<template>
  <div class="cb-page">
    <PageHeader title="智能补货引擎"
                description="按 SKU 批量试算：保护期需求 D_prot → 安全库存 SS = Z·σd·√L → 目标库存 S = D_prot + SS → 缺口 Q = max(0, S − IP)，再依次收敛 MOQ / 整箱 / 产能 / 预算 / 仓位 / 保质期 / 调拨。所有数量由确定性算法给出，AI 不参与计算。">
      <template #actions>
        <el-button size="small" @click="loadRules">刷新规则</el-button>
        <el-button size="small" @click="loadTasks">刷新任务</el-button>
      </template>
    </PageHeader>

    <div class="cb-grid cols-4" style="margin-bottom: 12px">
      <StatTile label="任务总数" :value="overview.total_tasks ?? 0" hint="全部状态" />
      <StatTile label="待审批" :value="overview.pending_approval ?? 0" hint="READY_FOR_REVIEW" />
      <StatTile label="高风险任务" :value="overview.high_risk_tasks ?? 0" hint="含 HIGH 风险 SKU" />
      <StatTile label="在途金额" :value="overview.open_amount ?? 0" hint="未驳回/未发货合计" />
    </div>

    <div class="cb-grid cols-2">
      <!-- ---------------- 试算 ---------------- -->
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">批量试算</h3>
          <StatusTag v-if="preview" :status="preview.plan_type === 'SMART' ? 'SUCCESS' : 'PENDING'"
                     :label="preview.demand_source" /></div>
        <div class="cb-card-body">
          <el-form label-position="top">
            <el-form-item label="SKU（可多选）">
              <el-select v-model="form.sku_ids" multiple filterable style="width: 100%"
                         placeholder="选择需要补货的 SKU">
                <el-option v-for="s in skus" :key="s.id" :label="`${s.sku_code} (#${s.id})`" :value="s.id" />
              </el-select>
            </el-form-item>
            <el-form-item label="补货方式">
              <el-radio-group v-model="form.plan_type">
                <el-radio-button value="SMART">智能（必须引用成功预测）</el-radio-button>
                <el-radio-button value="NORMAL">普通（历史均值代理）</el-radio-button>
              </el-radio-group>
            </el-form-item>
            <el-form-item v-if="form.plan_type === 'SMART'" label="预测任务（多 SKU 必须指定）">
              <el-select v-model="form.forecast_task_id" clearable filterable style="width: 100%"
                         placeholder="该 SKU 最近一次成功预测">
                <el-option v-for="t in forecastTasks" :key="t.id"
                           :label="`任务 #${t.id} · ${t.horizon_days} 天 · ${t.selected_algorithm || 'AUTO'}`" :value="t.id" />
              </el-select>
            </el-form-item>
            <el-form-item label="补货规则">
              <el-select v-model="form.rule_id" clearable style="width: 100%" placeholder="默认规则">
                <el-option v-for="r in rules" :key="r.id"
                           :label="`${r.name} · 服务水平 ${(r.service_level * 100).toFixed(0)}% · 预算 ${r.budget_limit ?? '不限制'}`"
                           :value="r.id" />
              </el-select>
            </el-form-item>
          </el-form>
          <div style="display: flex; gap: 8px; flex-wrap: wrap">
            <el-button v-permission="buttonPermissionCode('/replenishment/planner', 'run-replenishment')" type="primary" :loading="busy" :disabled="!form.sku_ids.length" @click="runPreview">试算</el-button>
            <el-button v-permission="buttonPermissionCode('/replenishment/planner', 'run-replenishment')" :loading="busy" :disabled="!form.sku_ids.length" @click="createTask">生成任务（待审批）</el-button>
          </div>
          <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon
                    style="margin-top: 10px" />
        </div>
      </section>

      <!-- ---------------- 试算结果 ---------------- -->
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">计算结果</h3></div>
        <div class="cb-card-body">
          <template v-if="preview">
            <div class="calc-grid">
              <div class="calc-item"><span class="cb-muted">计划数量</span><b>{{ preview.total_qty ?? 0 }}</b></div>
              <div class="calc-item"><span class="cb-muted">计划金额</span><b>{{ preview.total_amount ?? 0 }}</b></div>
              <div class="calc-item"><span class="cb-muted">预算上限</span><b>{{ preview.rule?.budget_limit ?? '不限制' }}</b></div>
              <div class="calc-item"><span class="cb-muted">已占用预算</span><b>{{ preview.budget?.budget_committed ?? 0 }}</b></div>
            </div>
            <div v-if="preview.warnings?.length" style="margin-top: 8px">
              <el-alert v-for="(w, i) in preview.warnings" :key="i" :title="w" type="warning"
                        :closable="false" show-icon style="margin-bottom: 4px" />
            </div>
            <el-table :data="preview.items || []" size="small" style="margin-top: 10px">
              <el-table-column prop="sku_code" label="SKU" width="76" />
              <el-table-column prop="inventory_position" label="IP" width="56" align="right" />
              <el-table-column prop="forecast_demand" label="D_prot" :formatter="(row: any) => num(row.forecast_demand)" width="66" align="right" />
              <el-table-column prop="safety_stock" label="SS" :formatter="(row: any) => num(row.safety_stock)" width="58" align="right" />
              <el-table-column prop="reorder_point" label="ROP" :formatter="(row: any) => num(row.reorder_point)" width="62" align="right" />
              <el-table-column prop="target_stock" label="S" :formatter="(row: any) => num(row.target_stock)" width="58" align="right" />
              <el-table-column prop="suggested_qty" label="Q" width="52" align="right" />
              <el-table-column prop="suggested_amount" label="金额" width="72" align="right" />
              <el-table-column label="风险" width="72">
                <template #default="{ row }"><StatusTag :status="row.risk_level === 'HIGH' ? 'FAILED' : row.risk_level === 'MEDIUM' ? 'PENDING' : 'SUCCESS'" :label="row.risk_level" /></template>
              </el-table-column>
              <el-table-column prop="suggestion_type" label="方式" width="72" />
            </el-table>
          </template>
          <EmptyState v-else title="还没有试算结果" description="选择 SKU 后点击「试算」查看 SS / ROP / S / Q 与约束收敛过程" />
        </div>
      </section>
    </div>

    <!-- ---------------- 任务与状态机 ---------------- -->
    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">补货任务</h3>
        <div style="display: flex; gap: 8px">
          <el-select v-model="statusFilter" size="small" clearable placeholder="全部状态" style="width: 170px" @change="loadTasks">
            <el-option v-for="s in statuses" :key="s" :label="s" :value="s" />
          </el-select>
          <el-button size="small" @click="loadTasks">刷新</el-button>
        </div>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="tasks" size="small" highlight-current-row @row-click="openTask">
          <el-table-column prop="task_no" label="任务号" width="170" />
          <el-table-column prop="plan_type" label="类型" width="80" />
          <el-table-column prop="demand_source" label="需求来源" width="120" />
          <el-table-column prop="total_qty" label="数量" width="80" align="right" />
          <el-table-column prop="total_amount" label="金额" width="110" align="right" />
          <el-table-column label="风险" width="110">
            <template #default="{ row }">
              <span class="cb-muted">H {{ row.risk_summary?.counts?.HIGH ?? 0 }} / M {{ row.risk_summary?.counts?.MEDIUM ?? 0 }} / L {{ row.risk_summary?.counts?.LOW ?? 0 }}</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="150">
            <template #default="{ row }"><StatusTag :status="row.status" /></template>
          </el-table-column>
          <el-table-column label="创建时间" width="170">
            <template #default="{ row }">{{ (row.created_at || '').replace('T', ' ').slice(0, 19) }}</template>
          </el-table-column>
        </el-table>
        <EmptyState v-if="!tasks.length" title="暂无补货任务" description="试算后点击「生成任务」创建" />
      </div>
    </section>

    <!-- ---------------- 详情 ---------------- -->
    <section v-if="detail" class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">{{ detail.task_no }}</h3>
        <div style="display: flex; gap: 8px; align-items: center">
          <StatusTag :status="detail.status" />
          <el-button size="small" @click="detail = null">收起</el-button>
        </div>
      </div>
      <div class="cb-card-body">
        <el-descriptions :column="4" size="small" border>
          <el-descriptions-item label="需求来源">{{ detail.demand_source }}</el-descriptions-item>
          <el-descriptions-item label="预测任务">{{ detail.forecast_task_id ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="规则版本">{{ detail.rules_version }}</el-descriptions-item>
          <el-descriptions-item label="合计金额">{{ detail.total_amount }} {{ detail.currency }}</el-descriptions-item>
          <el-descriptions-item label="提交人">{{ detail.submitted_by ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="审批人">{{ detail.approved_by ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="可流转到">
            {{ (detail.allowed_transitions || []).join(' / ') || '终态' }}
          </el-descriptions-item>
          <el-descriptions-item label="幂等键">{{ detail.idempotency_key ?? '—' }}</el-descriptions-item>
        </el-descriptions>

        <div v-if="detail.warnings?.length" style="margin-top: 8px">
          <el-alert v-for="(w, i) in detail.warnings" :key="i" :title="w" type="warning"
                    :closable="false" show-icon style="margin-bottom: 4px" />
        </div>

        <div class="section-sub">明细（点行展开约束收敛过程）</div>
        <el-table :data="detail.items || []" size="small">
          <el-table-column type="expand">
            <template #default="{ row }">
              <div style="padding: 4px 16px 12px">
                <div class="cb-muted" style="font-size: 12px">决策说明：{{ row.reason }}</div>
                <pre class="cb-pre">{{ JSON.stringify(row.adjustments || [], null, 2) }}</pre>
              </div>
            </template>
          </el-table-column>
          <el-table-column prop="sku_id" label="SKU" width="70" />
          <el-table-column prop="on_hand" label="在库" width="70" align="right" />
          <el-table-column prop="in_transit" label="在途" width="70" align="right" />
          <el-table-column prop="committed" label="已承诺" width="80" align="right" />
          <el-table-column prop="inventory_position" label="IP" width="80" align="right" />
          <el-table-column prop="forecast_demand" label="D_prot" :formatter="(row: any) => num(row.forecast_demand)" width="84" align="right" />
          <el-table-column prop="safety_stock" label="SS" :formatter="(row: any) => num(row.safety_stock)" width="76" align="right" />
          <el-table-column prop="reorder_point" label="ROP" :formatter="(row: any) => num(row.reorder_point)" width="84" align="right" />
          <el-table-column prop="target_stock" label="S" :formatter="(row: any) => num(row.target_stock)" width="76" align="right" />
          <el-table-column prop="raw_quantity" label="原始" width="70" align="right" />
          <el-table-column prop="suggested_qty" label="建议" width="70" align="right" />
          <el-table-column prop="expected_stockout_date" label="预计缺货" width="110" />
          <el-table-column prop="risk_level" label="风险" width="80" />
        </el-table>

        <div class="section-sub">审批与状态流转</div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center">
          <el-input v-model="comment" size="small" placeholder="审批意见 / 驳回理由（驳回必填）" style="width: 280px" />
          <el-button v-permission="buttonPermissionCode('/replenishment/planner', 'decide-replenishment')" size="small" type="primary" :disabled="detail.status !== 'READY_FOR_REVIEW'" @click="decide(true)">通过</el-button>
          <el-button v-permission="buttonPermissionCode('/replenishment/planner', 'decide-replenishment')" size="small" type="danger" :disabled="detail.status !== 'READY_FOR_REVIEW'" @click="decide(false)">驳回</el-button>
          <el-input v-model="evidenceUrl" size="small" placeholder="凭证 URL（PURCHASE_ORDERED / SHIPPED 必填）" style="width: 300px" />
          <el-button v-permission="buttonPermissionCode('/replenishment/planner', 'fulfill-replenishment')" v-for="target in detail.allowed_transitions || []" :key="target" size="small"
                     @click="transition(target)">→ {{ target }}</el-button>
        </div>
        <div class="cb-hint" style="margin-top: 8px">
          审批人必须与提交人不同（服务端强制 403）；进入 PURCHASE_ORDERED / SHIPPED 必须提供凭证链接。
        </div>

        <div class="section-sub">快照与可复现性</div>
        <div style="display: flex; gap: 8px; align-items: center">
          <el-button size="small" @click="loadSnapshots">查看快照链</el-button>
          <el-button v-permission="buttonPermissionCode('/replenishment/planner', 'run-replenishment')" size="small" type="primary" plain @click="verify">校验可复现</el-button>
          <span v-if="verifyResult" class="cb-muted" style="font-size: 12px">
            {{ verifyResult.identical ? '✓ 同一输入 → 同一输出' : '✗ 重算结果不一致' }}
            · hash {{ verifyResult.snapshot_hash }}
          </span>
        </div>
        <el-table v-if="snapshots.length" :data="snapshots" size="small" style="margin-top: 8px">
          <el-table-column prop="stage" label="阶段" width="160" />
          <el-table-column prop="input_hash" label="输入哈希" width="290" />
          <el-table-column prop="service_level" label="服务水平" width="100" />
          <el-table-column prop="created_at" label="时间" />
        </el-table>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import StatusTag from '@/components/StatusTag.vue'
import EmptyState from '@/components/EmptyState.vue'
import { commerceApi, forecastEngineApi, replenishmentEngineApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const STATUSES = ['DRAFT', 'READY_FOR_REVIEW', 'APPROVED', 'REJECTED', 'EXECUTING',
  'PURCHASE_ORDERED', 'INSPECTED', 'SHIPPED']
const statuses = STATUSES

const skus = ref<any[]>([])
const forecastTasks = ref<any[]>([])
const rules = ref<any[]>([])
const tasks = ref<any[]>([])
const overview = ref<any>({})
const statusFilter = ref<string>('')
const preview = ref<any>(null)
const detail = ref<any>(null)
const snapshots = ref<any[]>([])
const verifyResult = ref<any>(null)
const comment = ref('')
const evidenceUrl = ref('')
const busy = ref(false)
const error = ref('')

const num = (v: any) => (v === null || v === undefined ? '—' : Number(v).toFixed(1))

const form = reactive<any>({
  sku_ids: [], plan_type: 'SMART', forecast_task_id: null, rule_id: null
})

async function loadSkus() {
  const res = await commerceApi.skus()
  skus.value = Array.isArray(res) ? res : (res as any).items || []
}
async function loadForecastTasks() {
  try {
    const res = await forecastEngineApi.tasks({ page: 1, page_size: 30 })
    forecastTasks.value = (res.items || []).filter((t: any) => t.status === 'SUCCESS')
  } catch { forecastTasks.value = [] }
}
async function loadRules() {
  try { rules.value = await replenishmentEngineApi.rules() } catch { rules.value = [] }
}
async function loadTasks() {
  const body: any = { page: 1, page_size: 20 }
  if (statusFilter.value) body.status = statusFilter.value
  const res = await replenishmentEngineApi.tasks(body)
  tasks.value = res.items || []
}
async function loadOverview() {
  try { overview.value = await replenishmentEngineApi.overview() } catch { overview.value = {} }
}

function payload() {
  return {
    sku_ids: form.sku_ids,
    plan_type: form.plan_type,
    forecast_task_id: form.plan_type === 'SMART' ? form.forecast_task_id || undefined : undefined,
    rule_id: form.rule_id || undefined
  }
}

async function runPreview() {
  busy.value = true
  error.value = ''
  try {
    preview.value = await replenishmentEngineApi.preview(payload())
  } catch (e: any) {
    preview.value = null
    error.value = e?.response?.data?.message || e?.message || '试算失败'
  } finally { busy.value = false }
}

async function createTask() {
  busy.value = true
  error.value = ''
  try {
    const task = await replenishmentEngineApi.createTask(payload())
    ElMessage.success(`已创建任务 ${task.task_no}`)
    await Promise.all([loadTasks(), loadOverview()])
    await openTask(task)
  } catch (e: any) {
    error.value = e?.response?.data?.message || e?.message || '创建失败'
  } finally { busy.value = false }
}

async function openTask(row: any) {
  detail.value = await replenishmentEngineApi.taskDetail(row.id ?? row.task_id ?? row)
  snapshots.value = []
  verifyResult.value = null
}
async function decide(approve: boolean) {
  try {
    detail.value = await replenishmentEngineApi.decide(detail.value.id, approve, comment.value)
    ElMessage.success(approve ? '已通过' : '已驳回')
    await Promise.all([loadTasks(), loadOverview()])
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '审批失败（审批人不能是提交人）')
  }
}
async function transition(target: string) {
  try {
    detail.value = await replenishmentEngineApi.transition(detail.value.id, target,
      { evidence_url: evidenceUrl.value || undefined, note: comment.value || undefined })
    ElMessage.success(`已流转到 ${target}`)
    await Promise.all([loadTasks(), loadOverview()])
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '流转失败')
  }
}
async function loadSnapshots() {
  snapshots.value = await replenishmentEngineApi.snapshots(detail.value.id)
}
async function verify() {
  verifyResult.value = await replenishmentEngineApi.verify(detail.value.id)
}

onMounted(async () => {
  await Promise.all([loadSkus(), loadForecastTasks(), loadRules(), loadTasks(), loadOverview()])
})
</script>

<style scoped>
.calc-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 6px;
}
.calc-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  font-size: 12px;
}
.calc-item b { font-size: 16px; font-weight: 600; font-variant-numeric: tabular-nums; }
.section-sub {
  margin: 16px 0 8px;
  font-size: 12px;
  font-weight: 600;
  color: var(--el-text-color-secondary);
}
</style>
