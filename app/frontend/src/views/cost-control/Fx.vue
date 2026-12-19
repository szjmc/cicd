<template>
  <div class="cb-page">
    <PageHeader title="汇率中心"
      description="汇率方向只有一个口径：USD/CNY 7.20 = 1 美元换 7.20 人民币。商品售价和平台佣金是美元，采购/头程/配送/仓储是人民币，所以汇率一动只能按币种分项重算——把总成本整体乘一个系数会算错。波动分档：≤1% 只记录、1–2% 提示、2–3% 只模拟、>3% 触发正式重算、>5% 必须人工复核。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/fx/*</el-tag>
        <el-tag size="small" :type="latestStatus === 'VALID' ? 'success' : latestStatus === 'STALE' ? 'warning' : 'danger'">
          最新 {{ pair }} {{ latestRate === null ? '缺失' : latestRate }}（{{ latestStatus }}）
        </el-tag>
      </template>
      <template #actions>
        <el-button v-permission="buttonPermissionCode('/cost-control/fx', 'manage-fx')" size="small" @click="dlgManual = true">录入汇率</el-button>
        <el-button v-permission="buttonPermissionCode('/cost-control/fx', 'manage-fx')" size="small" @click="openConfig">分档阈值</el-button>
        <el-button v-permission="buttonPermissionCode('/cost-control/fx', 'manage-fx')" size="small" type="primary" :loading="busy" @click="doFetch">取实时行情</el-button>
        <el-button size="small" @click="loadAll">刷新</el-button>
      </template>
    </PageHeader>

    <div class="kpis">
      <div class="kpi"><div class="n">{{ latestRate === null ? '缺失' : latestRate }}</div><div class="l">{{ pair }} 最新有效汇率</div>
        <div class="s">{{ latest?.source || '—' }} · {{ latest?.age_hours !== null && latest?.age_hours !== undefined ? latest.age_hours.toFixed(1) + ' 小时前' : '—' }}</div></div>
      <div class="kpi"><div class="n">{{ rates.length }}</div><div class="l">已记录汇率</div>
        <div class="s">可疑 {{ suspectCount }} 条（不参与计算）</div></div>
      <div class="kpi warn"><div class="n">{{ alerts.length }}</div><div class="l">波动告警</div>
        <div class="s">最高档 {{ alerts[0]?.band || '—' }}</div></div>
      <div class="kpi"><div class="n">{{ cfg.fx?.recalc !== undefined ? (cfg.fx.recalc * 100).toFixed(0) + '%' : '—' }}</div>
        <div class="l">触发重算阈值</div>
        <div class="s">复核 {{ cfg.fx?.high_risk !== undefined ? (cfg.fx.high_risk * 100).toFixed(0) + '%' : '—' }} · 来源 {{ cfg.source || '—' }}</div></div>
    </div>

    <div class="grid">
      <!-- 行情 -->
      <section class="cb-card cb-span">
        <div class="cb-card-head">
          <h3 class="cb-card-title">汇率历史</h3>
          <div class="filters">
            <el-select v-model="fPair" size="small" style="width: 130px" @change="loadRates">
              <el-option v-for="p in pairs" :key="p" :label="p" :value="p" />
            </el-select>
            <el-select v-model="fStatus" size="small" style="width: 130px" clearable placeholder="全部状态" @change="loadRates">
              <el-option label="VALID" value="VALID" />
              <el-option label="SUSPECT" value="SUSPECT" />
              <el-option label="REJECTED" value="REJECTED" />
            </el-select>
          </div>
        </div>
        <div class="cb-card-body tight">
          <el-table :data="filteredRates" size="small" border max-height="420">
            <el-table-column prop="id" label="#" width="58" />
            <el-table-column prop="pair" label="币种对" width="96" />
            <el-table-column label="汇率" width="104">
              <template #default="{ row }"><b>{{ Number(row.rate).toFixed(4) }}</b></template>
            </el-table-column>
            <el-table-column label="变化" width="92">
              <template #default="{ row }">
                <span :class="tone(row.change_rate)">{{ signed(row.change_rate) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="档位" width="110">
              <template #default="{ row }">
                <el-tag size="small" :type="bandTone(row.band)">{{ bandLabel(row.band) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="96">
              <template #default="{ row }">
                <el-tag size="small" :type="row.status === 'VALID' ? 'success' : row.status === 'SUSPECT' ? 'danger' : 'info'">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="来源" width="128">
              <template #default="{ row }">
                <el-tooltip :content="row.source_detail || row.source" placement="top">
                  <span class="src">{{ row.source === 'API_PROVIDER' ? '实时行情' : row.source === 'MANUAL' ? '手工录入' : row.source }}</span>
                </el-tooltip>
              </template>
            </el-table-column>
            <el-table-column label="采集时间" width="140">
              <template #default="{ row }">{{ fmtTime(row.collected_at) }}</template>
            </el-table-column>
            <el-table-column label="操作" width="120" fixed="right">
              <template #default="{ row }">
                <el-button v-if="row.status !== 'VALID'" v-permission="buttonPermissionCode('/cost-control/fx', 'manage-fx')" link type="primary" size="small" @click="openReview(row)">复核</el-button>
                <el-button v-permission="buttonPermissionCode('/cost-control/fx', 'manage-fx')" link size="small" @click="doRecalc(row)">按此重算</el-button>
              </template>
            </el-table-column>
          </el-table>
          <div class="note">可疑（方向填反 / 单笔 >15%）与已驳回的汇率不参与任何计算，也不会被 latest 取到。</div>
        </div>
      </section>

      <!-- 影响预览 -->
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">影响预览（分币种，不改成本）</h3></div>
        <div class="cb-card-body">
          <div class="row3">
            <el-form-item label="商品">
              <el-select v-model="impactItem" size="small" filterable clearable style="width: 100%" placeholder="可不选（取前几条）">
                <el-option v-for="i in items" :key="i.id" :label="`#${i.id} ${i.asin}`" :value="i.id" />
              </el-select>
            </el-form-item>
            <el-form-item label="新汇率">
              <el-input-number v-model="impactRate" size="small" :step="0.01" :precision="4" style="width: 100%" />
            </el-form-item>
            <el-form-item label=" ">
              <el-button v-permission="buttonPermissionCode('/cost-control/fx', 'manage-fx')" size="small" type="primary" :loading="busy" @click="doImpact">算影响</el-button>
            </el-form-item>
          </div>

          <template v-if="impact">
            <div class="imp-head">
              旧 {{ Number(impact.old_rate).toFixed(4) }} → 新 {{ Number(impact.new_rate).toFixed(4) }}
              <span :class="tone(impact.items?.[0]?.rate_change_pct)">{{ signed(impact.items?.[0]?.rate_change_pct) }}</span>
            </div>
            <div v-for="row in impact.items" :key="row.item_id" class="imp-row">
              <div class="imp-title">{{ row.asin }} · {{ row.title }}</div>
              <div class="imp-line">
                分币种口径：{{ money(row.old_cost_usd) }} → {{ money(row.new_cost_usd) }}
                （<span :class="tone(row.split_delta_usd)">{{ money(row.split_delta_usd) }}</span> USD）
              </div>
              <div class="imp-line muted">
                错误口径（把总成本整体乘一次）：{{ money(row.blanket_delta_usd) }} USD
                <el-tag v-if="row.blanket_differs" size="small" type="warning">两者不同，必须分币种</el-tag>
              </div>
              <div class="chips">
                <span v-for="(c, key) in row.components" :key="key" class="chip"
                  :class="{ off: !c.affected, na: c.old_usd === null }">
                  {{ compLabel(String(key)) }}
                  {{ c.old_usd === null ? '无数据' : c.affected ? '随汇率变' : '不受影响' }}
                </span>
              </div>
            </div>
            <el-button v-permission="buttonPermissionCode('/cost-control/fx', 'manage-fx')" size="small" type="primary" plain :loading="busy" @click="doRecalcFromImpact">按这个汇率触发重算</el-button>
          </template>
          <div v-else class="cb-empty">填一个新汇率点「算影响」，这里给出分币种对照。</div>
        </div>
      </section>
    </div>

    <!-- 告警 -->
    <section class="cb-card cb-span">
      <div class="cb-card-head">
        <h3 class="cb-card-title">波动告警（按当前阈值重新分级）</h3>
        <span class="hint">≤1% 的记录档不进告警</span>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="alerts" size="small" border max-height="280">
          <el-table-column prop="pair" label="币种对" width="100" />
          <el-table-column label="变化" width="96">
            <template #default="{ row }"><span :class="tone(row.change_rate)">{{ signed(row.change_rate) }}</span></template>
          </el-table-column>
          <el-table-column label="档位" width="130">
            <template #default="{ row }"><el-tag size="small" :type="bandTone(row.band)">{{ bandLabel(row.band) }}</el-tag></template>
          </el-table-column>
          <el-table-column label="建议动作" width="200">
            <template #default="{ row }">{{ actionLabel(row.action) }}</template>
          </el-table-column>
          <el-table-column prop="source" label="来源" width="120" />
          <el-table-column label="时间" width="150">
            <template #default="{ row }">{{ fmtTime(row.collected_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="120">
            <template #default="{ row }">
              <el-button v-permission="buttonPermissionCode('/cost-control/fx', 'manage-fx')" link size="small" type="primary" @click="doRecalc(row)">按此重算</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- 录入 -->
    <el-dialog v-model="dlgManual" title="录入汇率" width="520px">
      <el-form label-position="top" size="small">
        <div class="row3">
          <el-form-item label="基准币种"><el-input v-model="mForm.base_ccy" /></el-form-item>
          <el-form-item label="目标币种"><el-input v-model="mForm.quote_ccy" /></el-form-item>
          <el-form-item label="汇率"><el-input-number v-model="mForm.rate" :step="0.01" :precision="4" style="width: 100%" /></el-form-item>
        </div>
        <div class="hint-line">
          口径：1 {{ mForm.base_ccy }} = {{ mForm.rate }} {{ mForm.quote_ccy }}（方向填反会被判可疑）
        </div>
        <el-form-item label="来源"><el-input v-model="mForm.source_detail" placeholder="例如：央行中间价 / 供应商报价单" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlgManual = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/cost-control/fx', 'manage-fx')" size="small" type="primary" :loading="busy" @click="submitManual">保存</el-button>
      </template>
    </el-dialog>

    <!-- 复核 -->
    <el-dialog v-model="dlgReview" :title="`复核汇率 #${cur?.id || ''}`" width="480px">
      <div class="hint-line">{{ cur?.pair }} {{ cur?.rate }} · {{ cur?.status_note || '' }}</div>
      <el-form label-position="top" size="small">
        <el-form-item label="结论">
          <el-radio-group v-model="rForm.result">
            <el-radio value="APPROVED">通过（可用于正式重算）</el-radio>
            <el-radio value="REJECTED">驳回（永久排除）</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="说明（驳回时必填）"><el-input v-model="rForm.note" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlgReview = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/cost-control/fx', 'manage-fx')" size="small" type="primary" :loading="busy" @click="doReview">提交</el-button>
      </template>
    </el-dialog>

    <!-- 分档阈值 -->
    <el-dialog v-model="dlgConfig" title="汇率波动分档阈值" width="520px">
      <el-form label-position="top" size="small">
        <div class="row2">
          <el-form-item label="只记录（≤）"><el-input-number v-model="cfgForm.alert" :step="0.005" :precision="3" style="width: 100%" /></el-form-item>
          <el-form-item label="提示（≤）"><el-input-number v-model="cfgForm.notice" :step="0.005" :precision="3" style="width: 100%" /></el-form-item>
        </div>
        <div class="row2">
          <el-form-item label="触发重算（≤）"><el-input-number v-model="cfgForm.recalc" :step="0.005" :precision="3" style="width: 100%" /></el-form-item>
          <el-form-item label="必须复核（>）"><el-input-number v-model="cfgForm.high_risk" :step="0.005" :precision="3" style="width: 100%" /></el-form-item>
        </div>
        <el-form-item label="变更原因（必填）"><el-input v-model="cfgForm.reason" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlgConfig = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/cost-control/fx', 'manage-fx')" size="small" type="primary" :loading="busy" @click="saveConfig">保存为新版本</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { fxApi, selectionApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const cfg = ref<any>({})
const rates = ref<any[]>([])
const alerts = ref<any[]>([])
const latest = ref<any>(null)
const items = ref<any[]>([])
const busy = ref(false)
const fPair = ref('USD/CNY')
const fStatus = ref('')
const pair = ref('USD/CNY')
const impactItem = ref<number | null>(null)
const impactRate = ref<number | null>(null)
const impact = ref<any>(null)
const dlgManual = ref(false)
const dlgReview = ref(false)
const dlgConfig = ref(false)
const cur = ref<any>(null)

const mForm = reactive<any>({ base_ccy: 'USD', quote_ccy: 'CNY', rate: 7.2, source_detail: '' })
const rForm = reactive<any>({ result: 'APPROVED', note: '' })
const cfgForm = reactive<any>({ alert: 0.01, notice: 0.02, recalc: 0.03, high_risk: 0.05, reason: '' })

const latestRate = computed(() => (latest.value?.rate === null || latest.value?.rate === undefined ? null : Number(latest.value.rate).toFixed(4)))
const latestStatus = computed(() => latest.value?.status || 'MISSING')
const pairs = computed(() => cfg.value.pairs || ['USD/CNY'])
const suspectCount = computed(() => rates.value.filter((r) => r.status === 'SUSPECT').length)
const filteredRates = computed(() => {
  let list = rates.value
  if (fPair.value) list = list.filter((r) => r.pair === fPair.value)
  if (fStatus.value) list = list.filter((r) => r.status === fStatus.value)
  return list
})

const signed = (v: any) => (v === null || v === undefined ? '—' : (Number(v) >= 0 ? '+' : '') + (Number(v) * 100).toFixed(2) + '%')
const money = (v: any) => (v === null || v === undefined ? '未知' : Number(v).toFixed(2))
const tone = (v: any) => (v === null || v === undefined ? '' : Number(v) > 0 ? 'up' : Number(v) < 0 ? 'down' : '')
const fmtTime = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 16) : '—')
const bandLabel = (b: string) => (({ RECORD: '只记录', NOTICE: '提示', SIMULATE: '只模拟', RECALC: '触发重算', MANUAL_REVIEW: '人工复核' } as any)[b] || b || '—')
const bandTone = (b: string) => (({ RECORD: 'info', NOTICE: 'info', SIMULATE: 'warning', RECALC: 'warning', MANUAL_REVIEW: 'danger' } as any)[b] || 'info')
const actionLabel = (a: string) => (({ NONE: '不动成本', NOTIFY: '提示相关人', SIMULATE: '只跑情景模拟', RECALC: '按分币种重算成本', REVIEW: '先人工复核' } as any)[a] || a || '—')
const compLabel = (k: string) => (({
  purchase: '采购', first_leg: '头程', last_leg: '尾程', fulfillment: '配送', storage: '仓储',
  ad_reserve: '广告预留', platform_fee: '平台佣金', supplier_quote: '供应商报价'
} as any)[k] || k)

async function loadConfig() {
  const d = await fxApi.config()
  cfg.value = d
  Object.assign(cfgForm, { alert: d.fx?.alert ?? 0.01, notice: d.fx?.notice ?? 0.02, recalc: d.fx?.recalc ?? 0.03, high_risk: d.fx?.high_risk ?? 0.05 })
}

async function loadLatest() {
  try {
    latest.value = await fxApi.latest('USD', 'CNY')
    // 影响预览的默认新汇率：在最新有效汇率上取 +3%，让「分币种 vs 只乘总成本」的差异看得见
    if (latest.value?.rate && !impactRate.value) {
      impactRate.value = Number((Number(latest.value.rate) * 1.03).toFixed(4))
    }
  } catch { latest.value = null }
}

async function loadRates() {
  try {
    const d = await fxApi.rates({ limit: 100 })
    rates.value = d.items || []
  } catch (e: any) { ElMessage.error(e?.message || '读取汇率失败') }
}

async function loadAlerts() {
  try {
    const d = await fxApi.alerts({ limit: 30 })
    alerts.value = d.items || []
  } catch { alerts.value = [] }
}

async function loadItems() {
  try {
    const d = await selectionApi.items({ limit: 60 })
    items.value = d.items || []
  } catch { /* ignore */ }
}

async function doFetch() {
  busy.value = true
  try {
    const d = await fxApi.fetch({ pairs: [['USD', 'CNY'], ['CNY', 'USD'], ['EUR', 'CNY']] })
    const skipped = (d.skipped || []).length
    ElMessage.success(d.saved > 0
      ? `已从 ${d.provider} 取到 ${d.saved} 条真实行情`
      : `行情源未更新：${skipped} 个币种对与上一发布时点相同，未重复落库`)
    loadAll()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || e?.message || '取数失败（未写入任何数据）')
  } finally { busy.value = false }
}

async function submitManual() {
  busy.value = true
  try {
    const d = await fxApi.create({ ...mForm, source: 'MANUAL' })
    ElMessage.success(`已记录：${d.pair} ${d.rate}（档位 ${bandLabel(d.band)}${d.dedupe ? '，重复已去重' : ''}）`)
    dlgManual.value = false
    loadAll()
  } catch (e: any) { ElMessage.error(e?.response?.data?.message || e?.message || '录入失败') }
  finally { busy.value = false }
}

function openReview(row: any) {
  cur.value = row
  Object.assign(rForm, { result: 'APPROVED', note: '' })
  dlgReview.value = true
}

async function doReview() {
  busy.value = true
  try {
    const d = await fxApi.review(cur.value.id, rForm.result, rForm.note)
    ElMessage.success(rForm.result === 'APPROVED' ? '复核通过，可用于正式重算' : '已驳回，永久排除')
    dlgReview.value = false
    loadAll()
  } catch (e: any) { ElMessage.error(e?.response?.data?.message || e?.message || '复核失败') }
  finally { busy.value = false }
}

async function doImpact() {
  busy.value = true
  try {
    const q: any = {}
    if (impactRate.value) q.new_rate = impactRate.value
    if (impactItem.value) q.item_id = impactItem.value
    impact.value = await fxApi.impact(q)
  } catch (e: any) { ElMessage.error(e?.response?.data?.message || e?.message || '影响预览失败') }
  finally { busy.value = false }
}

async function doRecalc(row: any) {
  busy.value = true
  try {
    const d = await fxApi.recalc({ rate_id: row.id })
    if (d.action === 'REVIEW') ElMessage.warning(d.note || '需要先人工复核')
    else ElMessage.success(`${actionLabel(d.action)}：${d.note || ''}`)
    loadAll()
  } catch (e: any) { ElMessage.error(e?.response?.data?.message || e?.message || '重算失败') }
  finally { busy.value = false }
}

async function doRecalcFromImpact() {
  const target = rates.value.find((r) => fPair.value && r.pair === fPair.value && r.status === 'VALID')
  if (!target) return ElMessage.warning('还没有该币种对的有效汇率记录')
  doRecalc(target)
}

function openConfig() {
  Object.assign(cfgForm, {
    alert: cfg.value.fx?.alert ?? 0.01, notice: cfg.value.fx?.notice ?? 0.02,
    recalc: cfg.value.fx?.recalc ?? 0.03, high_risk: cfg.value.fx?.high_risk ?? 0.05, reason: ''
  })
  dlgConfig.value = true
}

async function saveConfig() {
  if (!cfgForm.reason) return ElMessage.warning('请填写变更原因')
  busy.value = true
  try {
    await fxApi.saveConfig({ alert: cfgForm.alert, notice: cfgForm.notice, recalc: cfgForm.recalc, high_risk: cfgForm.high_risk, by_currency: cfg.value.fx?.by_currency || {} }, cfgForm.reason)
    ElMessage.success('阈值已更新（新策略版本）')
    dlgConfig.value = false
    loadConfig()
  } catch (e: any) { ElMessage.error(e?.response?.data?.message || e?.message || '保存失败') }
  finally { busy.value = false }
}

function loadAll() { loadConfig(); loadLatest(); loadRates(); loadAlerts() }
onMounted(async () => { await loadConfig(); await loadLatest(); await loadRates(); await loadAlerts(); await loadItems() })
</script>

<style scoped>
.kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 14px; }
.kpi { border: 1px solid var(--cb-border); border-radius: 12px; padding: 12px 14px; background: #fff; }
.kpi .n { font-size: 22px; font-weight: 700; letter-spacing: -0.5px; }
.kpi .l { color: var(--cb-text-muted); font-size: 12px; }
.kpi .s { color: var(--cb-text-muted); font-size: 11px; margin-top: 2px; }
.kpi.warn .n { color: #c0392b; }
.grid { display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr); gap: 16px; margin-bottom: 16px; }
@media (max-width: 1280px) { .grid { grid-template-columns: 1fr; } }
.filters { display: flex; gap: 8px; }
.note { color: var(--cb-text-muted); font-size: 11.5px; padding: 8px 0; line-height: 1.6; }
.hint { color: var(--cb-text-muted); font-size: 12px; }
.up { color: #c0392b; font-weight: 600; }
.down { color: #1b7f4b; font-weight: 600; }
.imp-head { font-size: 13px; font-weight: 650; margin-bottom: 8px; display: flex; gap: 8px; align-items: baseline; }
.imp-row { border: 1px solid var(--cb-border); border-radius: 10px; padding: 10px 12px; margin-bottom: 10px; }
.imp-title { font-size: 12.5px; font-weight: 600; margin-bottom: 4px; }
.imp-line { font-size: 12px; color: var(--cb-text-secondary); line-height: 1.8; }
.imp-line.muted { color: var(--cb-text-muted); }
.chips { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
.chip { font-size: 11px; border-radius: 6px; padding: 1px 6px; background: #eef6ff; color: #1d4ed8; }
.chip.off { background: #f3f4f6; color: var(--cb-text-muted); }
.chip.na { background: #fff7ed; color: #b45309; }
.hint-line { font-size: 11.5px; color: var(--cb-text-muted); margin-bottom: 10px; }
.src { font-size: 12px; color: var(--cb-text-secondary); }
.row2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.row3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; align-items: end; }
</style>
