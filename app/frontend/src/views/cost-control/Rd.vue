<template>
  <div class="cb-page">
    <PageHeader title="研发一次性成本摊销"
      description="开模、打样、认证、专利这些钱不是「这个月花掉」就完事，要摊到每一件商品上才有意义。两种摊法：按首批数量一次摊完（FIRST_BATCH），或按月数摊到生命周期（LIFECYCLE）。月销为 0 或缺月销 → 单件摊销写「未知」，不除零、不猜。同一期重复计算只更新 revision，不叠加金额；项目终止后未摊余额冻结，历史摊销额不被覆盖。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/rd/*</el-tag>
        <el-tag size="small" type="danger">不除零 · 不重复摊 · 不覆盖历史</el-tag>
      </template>
      <template #actions>
        <el-button v-permission="buttonPermissionCode('/cost-control/rd', 'manage-rd')" size="small" type="primary" @click="dlgProject = true">立项</el-button>
        <el-button size="small" @click="loadAll">刷新</el-button>
      </template>
    </PageHeader>

    <div class="grid">
      <section class="cb-card cb-span">
        <div class="cb-card-head"><h3 class="cb-card-title">研发项目</h3><span class="hint">{{ projects.length }} 个</span></div>
        <div class="cb-card-body tight">
          <el-table :data="projects" size="small" border highlight-current-row @row-click="openProject">
            <el-table-column prop="project_code" label="编号" width="140" />
            <el-table-column prop="name" label="项目" min-width="180" show-overflow-tooltip />
            <el-table-column label="状态" width="110">
              <template #default="{ row }">
                <el-tag size="small" :type="row.status === 'ACTIVE' ? 'success' : row.status === 'TERMINATED' ? 'danger' : 'info'">
                  {{ row.status }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="expected_monthly_sales" label="预计月销" width="96" />
            <el-table-column prop="planned_first_batch_qty" label="首批量" width="90" />
          </el-table>
          <div class="note">{{ projects.length ? '' : '还没有研发项目，点右上「立项」建一个。' }}</div>
        </div>
      </section>

      <section class="cb-card cb-span">
        <div class="cb-card-head">
          <h3 class="cb-card-title">{{ detail ? detail.project_code + ' · ' + detail.name : '项目详情' }}</h3>
          <div v-if="detail" class="acts">
            <el-button v-permission="buttonPermissionCode('/cost-control/rd', 'manage-rd')" size="small" @click="dlgCost = true">录一次性成本</el-button>
            <el-button v-permission="buttonPermissionCode('/cost-control/rd', 'manage-rd')" size="small" type="primary" :loading="busy" @click="doAmortize">计算本期摊销</el-button>
            <el-button v-permission="buttonPermissionCode('/cost-control/rd', 'manage-rd')" size="small" @click="dlgTerminate = true">终止项目</el-button>
          </div>
        </div>
        <div class="cb-card-body tight">
          <template v-if="detail">
            <div class="sum">
              <div class="s-item"><div class="k">一次性成本合计</div><div class="v">{{ money(sum.total_one_time_cost) }}</div></div>
              <div class="s-item"><div class="k">本期摊销（合计）</div><div class="v">{{ money(periodTotal) }}</div>
                <div class="sub">{{ periodKey || '—' }}</div></div>
              <div class="s-item"><div class="k">未摊余额</div><div class="v">{{ money(remainingTotal) }}</div>
                <div class="sub">已摊 {{ money(amortizedTotal) }}</div></div>
              <div class="s-item"><div class="k">单件摊销（CNY/件）</div>
                <div class="v">{{ unit === null ? '未知' : money(unit) }}</div>
                <div class="sub">{{ unit === null ? '缺月销/首批量，不除零' : '按最新期次汇总' }}</div></div>
            </div>

            <h4 class="sec">成本项</h4>
            <el-table :data="detail.cost_items || []" size="small" border>
              <el-table-column prop="cost_type_label" label="类型" width="110" />
              <el-table-column prop="name" label="名称" min-width="150" show-overflow-tooltip />
              <el-table-column label="金额" width="120">
                <template #default="{ row }">{{ money(row.amount) }} {{ row.currency }}</template>
              </el-table-column>
              <el-table-column label="摊法" width="130">
                <template #default="{ row }">
                  {{ row.amortization_mode === 'FIRST_BATCH' ? '按首批量' : row.amortization_mode === 'LIFECYCLE' ? `按 ${row.amortization_months || 12} 个月` : '不摊' }}
                </template>
              </el-table-column>
              <el-table-column label="状态" width="90">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.voided_at ? 'info' : 'success'">{{ row.voided_at ? '已作废' : '有效' }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="80">
                <template #default="{ row }">
                  <el-button v-if="!row.voided_at" v-permission="buttonPermissionCode('/cost-control/rd', 'manage-rd')" link size="small" type="danger" @click="voidItem(row)">作废</el-button>
                </template>
              </el-table-column>
            </el-table>

            <h4 class="sec">摊销期次记录（同期限一条，revision 递增）</h4>
            <el-table :data="amo.items || []" size="small" border max-height="260">
              <el-table-column prop="period_key" label="期次" width="96" />
              <el-table-column prop="cost_item_id" label="成本项" width="86" />
              <el-table-column label="本期摊销" width="110"><template #default="{ row }">{{ money(row.amortized_amount) }}</template></el-table-column>
              <el-table-column label="累计" width="110"><template #default="{ row }">{{ money(row.cumulative_amount) }}</template></el-table-column>
              <el-table-column label="未摊" width="110"><template #default="{ row }">{{ money(row.remaining_amount) }}</template></el-table-column>
              <el-table-column label="单件" width="96"><template #default="{ row }">{{ money(row.unit_amortized_cost) }}</template></el-table-column>
              <el-table-column prop="revision" label="版本" width="70" />
              <el-table-column label="状态" width="120">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.status === 'OK' ? 'success' : 'warning'">{{ row.status_label || row.status }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="时间" width="150">
                <template #default="{ row }">{{ fmtTime(row.computed_at) }}</template>
              </el-table-column>
            </el-table>
            <div class="note">{{ amo.summary?.note || '' }}</div>
          </template>
          <div v-else class="cb-empty">左侧选一个项目查看成本项与摊销。</div>
        </div>
      </section>
    </div>

    <!-- 立项 -->
    <el-dialog v-model="dlgProject" title="研发项目立项" width="620px">
      <el-form label-position="top" size="small">
        <div class="row2">
          <el-form-item label="项目编号"><el-input v-model="pForm.project_code" placeholder="RD-2026-001" /></el-form-item>
          <el-form-item label="项目名称"><el-input v-model="pForm.name" /></el-form-item>
        </div>
        <div class="row3">
          <el-form-item label="预计月销"><el-input-number v-model="pForm.expected_monthly_sales" :min="0" :step="50" style="width: 100%" /></el-form-item>
          <el-form-item label="首批数量"><el-input-number v-model="pForm.planned_first_batch_qty" :min="0" :step="100" style="width: 100%" /></el-form-item>
          <el-form-item label="关联商品">
            <el-select v-model="pForm.linked_item_id" filterable clearable style="width: 100%" placeholder="可不关联">
              <el-option v-for="i in items" :key="i.id" :label="`#${i.id} ${i.asin}`" :value="i.id" />
            </el-select>
          </el-form-item>
        </div>
        <el-form-item label="备注"><el-input v-model="pForm.note" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlgProject = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/cost-control/rd', 'manage-rd')" size="small" type="primary" :loading="busy" @click="createProject">立项</el-button>
      </template>
    </el-dialog>

    <!-- 录成本项 -->
    <el-dialog v-model="dlgCost" title="录入一次性成本" width="600px">
      <el-form label-position="top" size="small">
        <div class="row2">
          <el-form-item label="成本类型">
            <el-select v-model="cForm.cost_type" style="width: 100%">
              <el-option v-for="t in costTypes" :key="t.code" :label="t.label" :value="t.code" />
            </el-select>
          </el-form-item>
          <el-form-item label="金额（&gt; 0，未知不要填 0）"><el-input-number v-model="cForm.amount" :min="0" :step="1000" style="width: 100%" /></el-form-item>
        </div>
        <el-form-item label="名称"><el-input v-model="cForm.name" /></el-form-item>
        <div class="row3">
          <el-form-item label="摊销方式">
            <el-select v-model="cForm.amortization_mode" style="width: 100%">
              <el-option v-for="m in modes" :key="m.code" :label="m.label" :value="m.code" />
            </el-select>
          </el-form-item>
          <el-form-item v-if="cForm.amortization_mode === 'LIFECYCLE'" label="摊销月数">
            <el-input-number v-model="cForm.amortization_months" :min="1" :max="120" style="width: 100%" />
          </el-form-item>
          <el-form-item v-if="cForm.amortization_mode === 'FIRST_BATCH'" label="首批数量">
            <el-input-number v-model="cForm.first_batch_qty" :min="1" :step="100" style="width: 100%" />
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlgCost = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/cost-control/rd', 'manage-rd')" size="small" type="primary" :loading="busy" @click="addCostItem">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="dlgTerminate" title="终止项目" width="460px">
      <el-form label-position="top" size="small">
        <el-form-item label="终止原因（必填）">
          <el-input v-model="terminateReason" type="textarea" :rows="2" placeholder="例如：改模成本过高，项目暂停" />
        </el-form-item>
      </el-form>
      <div class="note">终止后：不再新增摊销，未摊余额冻结保留，历史摊销额不会被改写。</div>
      <template #footer>
        <el-button size="small" @click="dlgTerminate = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/cost-control/rd', 'manage-rd')" size="small" type="danger" :loading="busy" @click="doTerminate">确认终止</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { rdApi, selectionApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const projects = ref<any[]>([])
const detail = ref<any>(null)
const amo = ref<any>({})
const unit = ref<number | null>(null)
const items = ref<any[]>([])
const costTypes = ref<any[]>([])
const modes = ref<any[]>([])
const busy = ref(false)
const dlgProject = ref(false)
const dlgCost = ref(false)
const dlgTerminate = ref(false)
const terminateReason = ref('')

const pForm = reactive<any>({ project_code: '', name: '', expected_monthly_sales: 500, planned_first_batch_qty: 1000, linked_item_id: null, note: '' })
const cForm = reactive<any>({ cost_type: 'DESIGN', name: '', amount: 0, amortization_mode: 'LIFECYCLE', amortization_months: 12, first_batch_qty: 1000 })

const sum = computed(() => amo.value.summary || {})
// 汇总口径：本期 = 各成本项最近一期摊销之和；未摊 = 各成本项未摊余额之和
const perItem = computed<any[]>(() => sum.value.items || [])
const periodTotal = computed(() => perItem.value.reduce((a, i) => a + (i.amortized_this_period || 0), 0))
const remainingTotal = computed(() => perItem.value.reduce((a, i) => a + (i.remaining_amount || 0), 0))
const amortizedTotal = computed(() => perItem.value.reduce((a, i) => a + (i.cumulative_amount || 0), 0))
const periodKey = computed(() => (amo.value.items || [])[0]?.period_key || '')
const money = (v: any) => (v === null || v === undefined ? '未知' : Number(v).toFixed(2))
const fmtTime = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 16) : '—')

async function loadProjects() {
  try {
    const d = await rdApi.projects({ limit: 50 })
    projects.value = d.items || []
    if (!detail.value && projects.value.length) openProject(projects.value[0])
  } catch (e: any) { ElMessage.error(e?.message || '读取项目失败') }
}

async function openProject(row: any) {
  try {
    detail.value = await rdApi.project(row.id)
    amo.value = await rdApi.amortization(row.id)
    if (row.linked_item_id) {
      const u = await rdApi.unitCost(row.linked_item_id)
      unit.value = u.unit_cost_cny
    } else unit.value = null
  } catch (e: any) { ElMessage.error(e?.message || '读取项目详情失败') }
}

async function createProject() {
  if (!pForm.project_code || !pForm.name) return ElMessage.warning('编号与名称必填')
  busy.value = true
  try {
    await rdApi.createProject({ ...pForm, status: 'ACTIVE', business_line: 'RESEARCH', currency: 'CNY' })
    ElMessage.success('已立项')
    dlgProject.value = false
    loadProjects()
  } catch (e: any) { ElMessage.error(e?.message || '立项失败') }
  finally { busy.value = false }
}

async function addCostItem() {
  if (!detail.value) return
  if (!cForm.amount) return ElMessage.warning('金额必须 > 0')
  busy.value = true
  try {
    await rdApi.addCostItem(detail.value.id, { ...cForm })
    ElMessage.success('成本项已录入')
    dlgCost.value = false
    openProject(detail.value)
  } catch (e: any) { ElMessage.error(e?.message || '录入失败') }
  finally { busy.value = false }
}

async function voidItem(row: any) {
  busy.value = true
  try {
    await rdApi.voidCostItem(row.id, '页面作废：口径重复')
    ElMessage.success('已作废（历史保留）')
    openProject(detail.value)
  } catch (e: any) { ElMessage.error(e?.message || '作废失败') }
  finally { busy.value = false }
}

async function doAmortize() {
  if (!detail.value) return
  busy.value = true
  try {
    const r = await rdApi.amortize(detail.value.id)
    ElMessage.success(`期次 ${r.period}：本期摊销 ${money(r.amortized_this_period)}，未摊 ${money(r.remaining_unamortized)}`)
    openProject(detail.value)
  } catch (e: any) { ElMessage.error(e?.message || '摊销计算失败') }
  finally { busy.value = false }
}

async function doTerminate() {
  if (!terminateReason.value) return ElMessage.warning('请填写终止原因')
  busy.value = true
  try {
    await rdApi.terminate(detail.value.id, terminateReason.value)
    ElMessage.success('项目已终止，未摊余额冻结')
    dlgTerminate.value = false
    loadProjects()
  } catch (e: any) { ElMessage.error(e?.message || '终止失败') }
  finally { busy.value = false }
}

function loadAll() { loadProjects(); if (detail.value) openProject(detail.value) }

onMounted(async () => {
  try {
    const t = await rdApi.costTypes()
    costTypes.value = t.items || []
    modes.value = t.modes || []
  } catch { /* 字典读不到不影响主流程 */ }
  const d = await selectionApi.items({ limit: 60 })
  items.value = d.items || []
  loadProjects()
})
</script>

<style scoped>
.grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.5fr); gap: 16px; }
@media (max-width: 1200px) { .grid { grid-template-columns: 1fr; } }
.acts { display: flex; gap: 6px; }
.sum { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 8px; }
.s-item { border: 1px solid var(--cb-border); border-radius: 10px; padding: 8px 10px; }
.s-item .k { font-size: 11.5px; color: var(--cb-text-muted); }
.s-item .v { font-size: 18px; font-weight: 700; letter-spacing: -0.4px; }
.s-item .sub { font-size: 11px; color: var(--cb-text-muted); margin-top: 2px; }
.sec { margin: 14px 0 8px; font-size: 13px; font-weight: 650; }
.note { color: var(--cb-text-muted); font-size: 11.5px; padding: 8px 0; line-height: 1.6; }
.hint { color: var(--cb-text-muted); font-size: 12px; }
.row2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.row3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; }
</style>
