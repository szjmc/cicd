<template>
  <div class="cb-page">
    <PageHeader title="成本重算任务与快照"
      description="所有成本变化最后都汇到这里：一条事件/一个参数/一次汇率波动 → 一个重算任务 → 一批成本与利润快照。同一事件重复触发命中幂等、不新建任务；FORECAST 情景只写旁路快照，不覆盖 ACTUAL；任务可暂停、取消、重跑。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/cost-control/recalc/tasks</el-tag>
        <el-tag size="small" type="danger">跌破门槛即告警</el-tag>
      </template>
      <template #actions>
        <el-button size="small" @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <div class="kpis">
      <div class="kpi"><div class="n">{{ tasks.length }}</div><div class="l">最近任务</div></div>
      <div class="kpi"><div class="n">{{ countOf('SUCCESS') }}</div><div class="l">成功</div></div>
      <div class="kpi warn"><div class="n">{{ countOf('FAILED') }}</div><div class="l">失败</div></div>
      <div class="kpi"><div class="n">{{ belowTotal }}</div><div class="l">累计跌破门槛商品次</div></div>
    </div>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">重算任务</h3>
        <div class="filters">
          <el-select v-model="fStatus" size="small" style="width: 130px" placeholder="全部状态" clearable @change="load">
            <el-option label="SUCCESS" value="SUCCESS" />
            <el-option label="RUNNING" value="RUNNING" />
            <el-option label="FAILED" value="FAILED" />
            <el-option label="PAUSED" value="PAUSED" />
            <el-option label="CANCELLED" value="CANCELLED" />
          </el-select>
          <el-select v-model="fType" size="small" style="width: 190px" placeholder="全部触发类型" clearable @change="load">
            <el-option v-for="t in eventTypes" :key="t" :label="eventLabel(t)" :value="t" />
          </el-select>
        </div>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="tasks" size="small" border class="tbl" @row-click="openTask">
          <el-table-column prop="id" label="#" width="70" />
          <el-table-column label="触发类型" width="150">
            <template #default="{ row }">
              <el-tag size="small" :type="row.event_type === 'FX_CHANGED' ? 'warning' : 'info'">
                {{ eventLabel(row.event_type) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="口径" width="85">
            <template #default="{ row }">
              <el-tag size="small" :type="row.mode === 'ACTUAL' ? 'success' : 'info'">{{ row.mode }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="原因" min-width="205" show-overflow-tooltip>
            <template #default="{ row }">{{ row.reason || '—' }}</template>
          </el-table-column>
          <el-table-column label="影响商品" width="85">
            <template #default="{ row }">{{ row.affected_item_count ?? '—' }}</template>
          </el-table-column>
          <el-table-column label="跌破门槛" width="85">
            <template #default="{ row }">
              <span :class="{ bad: (row.below_threshold_count || 0) > 0 }">{{ row.below_threshold_count ?? 0 }}</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="statusTone(row.status)">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="完成时间" width="135">
            <template #default="{ row }">{{ fmtTime(row.finished_at || row.started_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="150" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click.stop="openTask(row)">详情</el-button>
              <el-button v-if="row.status === 'RUNNING'" v-permission="buttonPermissionCode('/cost-control/recalc', 'manage-recalc')" link size="small" @click.stop="act(row, 'pause')">暂停</el-button>
              <el-button v-if="row.status === 'PAUSED'" v-permission="buttonPermissionCode('/cost-control/recalc', 'manage-recalc')" link size="small" @click.stop="act(row, 'resume')">继续</el-button>
              <el-button v-if="['FAILED','CANCELLED'].includes(row.status)" v-permission="buttonPermissionCode('/cost-control/recalc', 'manage-recalc')" link size="small" @click.stop="act(row, 'retry')">重跑</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div class="pager">
          <el-pagination background layout="total, prev, pager, next" :total="total" :page-size="size"
            :current-page="page" @current-change="(p: number) => { page = p; load() }" />
        </div>
      </div>
    </section>

    <!-- 商品快照 -->
    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">商品成本 / 利润快照</h3>
        <div class="filters">
          <el-select v-model="snapItem" size="small" filterable style="width: 320px" placeholder="选择商品查看快照" @change="loadSnap">
            <el-option v-for="i in items" :key="i.id" :label="`#${i.id} ${i.asin} ${i.title}`" :value="i.id" />
          </el-select>
          <el-select v-model="snapMode" size="small" style="width: 130px" @change="loadSnap">
            <el-option label="ACTUAL（正式）" value="ACTUAL" />
            <el-option label="FORECAST（旁路）" value="FORECAST" />
          </el-select>
        </div>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="snaps.costs || []" size="small" border class="tbl">
          <el-table-column prop="id" label="#" width="64" />
          <el-table-column label="口径" width="95">
            <template #default="{ row }">
              <el-tag size="small" :type="row.mode === 'ACTUAL' ? 'success' : 'info'">{{ row.mode }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="采购" width="90"><template #default="{ row }">{{ money(row.purchase_cost) }}</template></el-table-column>
          <el-table-column label="头程" width="90"><template #default="{ row }">{{ money(row.first_leg_cost) }}</template></el-table-column>
          <el-table-column label="尾程" width="90"><template #default="{ row }">{{ money(row.last_leg_cost) }}</template></el-table-column>
          <el-table-column label="关税" width="90"><template #default="{ row }">{{ money(row.customs_duty) }}</template></el-table-column>
          <el-table-column label="研发摊销" width="95"><template #default="{ row }">{{ money(row.amortized_rd_cost) }}</template></el-table-column>
          <el-table-column label="总成本" width="95">
            <template #default="{ row }"><b>{{ money(row.total_cost) }}</b> {{ row.currency }}</template>
          </el-table-column>
          <el-table-column label="缺项（不按 0 处理）" min-width="215">
            <template #default="{ row }">
              <template v-if="(row.breakdown?.missing_inputs || []).length">
                <el-tag v-for="m in row.breakdown.missing_inputs" :key="m" size="small" type="warning" class="m-tag">{{ m }}</el-tag>
              </template>
              <span v-else class="ok-txt">无</span>
            </template>
          </el-table-column>
          <el-table-column label="时间" width="145">
            <template #default="{ row }">{{ fmtTime(row.computed_at || row.created_at) }}</template>
          </el-table-column>
        </el-table>
        <el-table :data="snaps.profits || []" size="small" border class="tbl">
          <el-table-column prop="id" label="利润快照 #" width="110" />
          <el-table-column label="售价" width="100"><template #default="{ row }">{{ money(row.selling_price) }}</template></el-table-column>
          <el-table-column label="利润率" width="100">
            <template #default="{ row }">
              <span :class="{ bad: row.margin_rate !== null && row.margin_rate < (row.threshold ?? 0.3) }">
                {{ pct(row.margin_rate) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="门槛" width="90"><template #default="{ row }">{{ pct(row.threshold) }}</template></el-table-column>
          <el-table-column label="结论" width="130">
            <template #default="{ row }">
              <el-tag size="small" :type="row.margin_rate !== null && row.margin_rate < (row.threshold ?? 0.3) ? 'danger' : 'success'">
                {{ row.margin_rate !== null && row.margin_rate < (row.threshold ?? 0.3) ? '跌破门槛' : '达标' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="时间" width="150">
            <template #default="{ row }">{{ fmtTime(row.computed_at || row.created_at) }}</template>
          </el-table-column>
        </el-table>
        <div v-if="snapNote" class="note">{{ snapNote }}</div>
      </div>
    </section>

    <!-- 任务详情 -->
    <el-drawer v-model="dlg" :title="`重算任务 #${cur?.id || ''}`" size="620px">
      <template v-if="cur">
        <el-descriptions :column="2" size="small" border>
          <el-descriptions-item label="触发类型">{{ eventLabel(cur.event_type) }}</el-descriptions-item>
          <el-descriptions-item label="口径">{{ cur.mode }}</el-descriptions-item>
          <el-descriptions-item label="状态">{{ cur.status }}</el-descriptions-item>
          <el-descriptions-item label="幂等键">{{ cur.event_key }}</el-descriptions-item>
          <el-descriptions-item label="影响商品">{{ cur.affected_item_count ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="跌破门槛">{{ cur.below_threshold_count ?? 0 }}</el-descriptions-item>
          <el-descriptions-item label="原因" :span="2">{{ cur.reason || '—' }}</el-descriptions-item>
          <el-descriptions-item label="目标解析" :span="2">
            {{ cur.scope?.resolved?.by || '—' }} · {{ cur.scope?.resolved?.count ?? '—' }} 个商品
          </el-descriptions-item>
        </el-descriptions>

        <h4 class="sec">本次生效的参数版本</h4>
        <el-table :data="cur.param_versions || []" size="small" border>
          <el-table-column prop="param_key" label="参数" width="120" />
          <el-table-column label="值" width="110"><template #default="{ row }">{{ row.value ?? row.new_value ?? '—' }}</template></el-table-column>
          <el-table-column label="变化" width="100"><template #default="{ row }">{{ pct(row.change_pct) }}</template></el-table-column>
          <el-table-column label="来源 / 审批" min-width="200">
            <template #default="{ row }">
              {{ row.source || row.source_id || '—' }}
              <el-tag v-if="row.approval" size="small" type="success" class="m-tag">{{ row.approval }}</el-tag>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="!(cur.param_versions || []).length" class="note">该任务没有单独的参数字典（例如策略变更类）。</div>

        <h4 class="sec">执行信息</h4>
        <pre class="json">{{ JSON.stringify({ scope: cur.scope, started_at: cur.started_at, finished_at: cur.finished_at }, null, 2) }}</pre>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { costApi, selectionApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const tasks = ref<any[]>([])
const total = ref(0)
const page = ref(1)
const size = 20
const fStatus = ref('')
const fType = ref('')
const dlg = ref(false)
const cur = ref<any>(null)
const items = ref<any[]>([])
const snapItem = ref<number | null>(null)
const snapMode = ref('ACTUAL')
const snaps = ref<any>({})
const snapNote = ref('')

const eventTypes = ['ENV_EVENT', 'PARAM_APPROVED', 'FX_CHANGED', 'SUPPLIER_PRICE_CHANGED',
  'TARIFF_CHANGED', 'LOGISTICS_CHANGED', 'BASE_RATE_CHANGED', 'STRATEGY_CHANGED', 'MANUAL']

const eventLabel = (t: string) => (({
  ENV_EVENT: '环境事件', PARAM_APPROVED: '参数生效', FX_CHANGED: '汇率波动',
  SUPPLIER_PRICE_CHANGED: '供应商报价', TARIFF_CHANGED: '关税变化', LOGISTICS_CHANGED: '物流变化',
  BASE_RATE_CHANGED: '基线重建', STRATEGY_CHANGED: '策略变更', MANUAL: '人工触发'
} as any)[t] || t)
const statusTone = (s: string) => (({ SUCCESS: 'success', FAILED: 'danger', RUNNING: 'warning', PAUSED: 'info', CANCELLED: 'info' } as any)[s] || 'info')
const money = (v: any) => (v === null || v === undefined ? '未知' : Number(v).toFixed(2))
const pct = (v: any) => (v === null || v === undefined ? '—' : (Number(v) * 100).toFixed(1) + '%')
const fmtTime = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 16) : '—')
const countOf = (s: string) => tasks.value.filter((t) => t.status === s).length
const belowTotal = computed(() => tasks.value.reduce((a, t) => a + (t.below_threshold_count || 0), 0))

async function load() {
  try {
    const q: any = { page: page.value, limit: size }
    if (fStatus.value) q.status = fStatus.value
    if (fType.value) q.event_type = fType.value
    const d = await costApi.tasks(q)
    tasks.value = d.items || []
    total.value = d.total || tasks.value.length
  } catch (e: any) {
    ElMessage.error(e?.message || '读取重算任务失败')
  }
}

async function openTask(row: any) {
  try {
    cur.value = await costApi.task(row.id)
    dlg.value = true
  } catch (e: any) {
    ElMessage.error(e?.message || '读取任务详情失败')
  }
}

async function act(row: any, action: string) {
  try {
    await costApi.taskAction(row.id, action)
    ElMessage.success(`已执行 ${action}`)
    load()
  } catch (e: any) {
    ElMessage.error(e?.message || `${action} 失败`)
  }
}

async function loadItems() {
  try {
    const d = await selectionApi.items({ limit: 60 })
    items.value = d.items || []
    if (!snapItem.value && items.value.length) {
      snapItem.value = items.value[0].id
      loadSnap()
    }
  } catch { /* 商品列表读不到不影响任务列表 */ }
}

async function loadSnap() {
  if (!snapItem.value) return
  try {
    const d = await costApi.snapshots(snapItem.value, { mode: snapMode.value })
    snaps.value = d
    snapNote.value = d.note || ''
  } catch (e: any) {
    snaps.value = {}
    snapNote.value = e?.message || ''
  }
}

onMounted(() => { load(); loadItems() })
</script>

<style scoped>
.kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 14px; }
.kpi { border: 1px solid var(--cb-border); border-radius: 12px; padding: 12px 14px; background: #fff; }
.kpi .n { font-size: 22px; font-weight: 700; letter-spacing: -0.5px; }
.kpi .l { color: var(--cb-text-muted); font-size: 12px; }
.kpi.warn .n { color: #c0392b; }
.filters { display: flex; gap: 8px; }
.tbl { margin-bottom: 12px; }
.bad { color: #c0392b; font-weight: 650; }
.ok-txt { color: var(--cb-text-muted); }
.m-tag { margin-right: 4px; }
.note { color: var(--cb-text-muted); font-size: 12px; padding: 6px 0; }
.sec { margin: 16px 0 8px; font-size: 13px; font-weight: 650; }
.json { background: #0f172a; color: #cfe3ff; border-radius: 10px; padding: 12px; font-size: 11.5px; line-height: 1.6; overflow: auto; max-height: 320px; }
.pager { display: flex; justify-content: flex-end; padding-top: 8px; }
</style>
