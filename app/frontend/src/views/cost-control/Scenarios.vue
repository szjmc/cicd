<template>
  <div class="cb-page">
    <PageHeader title="成本四情景模拟"
      description="四档情景（乐观 / 基准 / 悲观 / 极端）的参数全部来自 scenario_profiles，不写死在代码里。改一个参数就是一个新版本，旧版本保留。模拟只写旁路（FORECAST），随时可查，但绝不覆盖正式成本。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/scenarios/*</el-tag>
        <el-tag size="small" type="warning">模拟 ≠ 正式成本</el-tag>
      </template>
      <template #actions>
        <el-button v-permission="buttonPermissionCode('/cost-control/scenarios', 'manage-scenarios')" size="small" @click="dlgProfile = true">改情景参数</el-button>
        <el-button size="small" @click="loadHistory">版本历史</el-button>
        <el-button size="small" @click="loadAll">刷新</el-button>
      </template>
    </PageHeader>

    <!-- 四档参数 -->
    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">现行四档参数（每格都是「相对基准的变化幅度」）</h3>
        <span class="hint">{{ profiles.length }} 个情景 · 参数键 {{ Object.keys(paramLabels).length }} 个</span>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="paramRows" size="small" border>
          <el-table-column prop="label" label="参数" min-width="170" fixed />
          <el-table-column v-for="p in profiles" :key="p.name" :label="`${p.label}（v${p.version}）`" width="150">
            <template #default="{ row }">
              <span :class="tone(p.params[row.key])">{{ pf(p.params[row.key]) }}</span>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- 模拟 -->
    <div class="bar">
      <span class="lbl">选商品</span>
      <el-select v-model="itemId" size="small" filterable style="width: 380px">
        <el-option v-for="i in items" :key="i.id" :label="`#${i.id} ${i.asin} ${i.title}`" :value="i.id" />
      </el-select>
      <el-input-number v-model="threshold" size="small" :min="0" :max="0.95" :step="0.05" style="width: 130px" />
      <span class="lbl">利润门槛</span>
      <el-button v-permission="buttonPermissionCode('/cost-control/scenarios', 'manage-scenarios')" size="small" type="primary" :loading="busy" @click="doSimulate">四情景模拟</el-button>
      <el-button v-permission="buttonPermissionCode('/cost-control/scenarios', 'manage-scenarios')" size="small" :loading="busy" @click="doBatch">批量模拟（前 20 个商品）</el-button>
    </div>

    <div v-if="result" class="results">
      <div v-for="(s, k) in result.scenarios" :key="k" class="sc-card" :class="String(s.risk_level).toLowerCase()">
        <div class="sc-head">
          <span class="sc-name">{{ s.label }}</span>
          <el-tag size="small" :type="riskTone(s.risk_level)">{{ s.risk_level_label || s.risk_level }}</el-tag>
        </div>
        <div class="sc-margin" :class="{ bad: !s.passes_threshold }">{{ pct(s.net_margin) }}</div>
        <div class="sc-sub">净利 {{ money(s.net_profit) }} · 成本 {{ money(s.total_cost) }} · 售价 {{ money(s.selling_price) }}</div>
        <div class="sc-delta">
          对基准：成本 {{ signed(s.vs_baseline?.cost_delta_pct) }} · 利润 {{ signed(s.vs_baseline?.profit_delta_pct) }}
        </div>
        <div class="sc-assume">
          <span v-for="(v, key) in s.assumptions" :key="key" class="chip" v-show="v !== '+0.0%' && v !== '0.0%'">
            {{ key }} {{ v }}
          </span>
        </div>
        <div class="sc-rec">{{ s.recommendation }}</div>
      </div>
    </div>
    <div v-else class="cb-empty">选一个商品点「四情景模拟」，结果全部由接口实时算出。</div>

    <div v-if="result" class="note">
      盈亏平衡价：{{ result.conclusion?.breakeven_price ?? '—' }} · 门槛 {{ pct(result.threshold) }} ·
      运行记录 #{{ result.run_id }} · 口径 {{ result.value_type }}
    </div>

    <!-- 批量 -->
    <section v-if="batch" class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">批量模拟结果（{{ batch.count ?? (batch.items || []).length }} 个商品）</h3></div>
      <div class="cb-card-body tight">
        <el-table :data="batch.items || []" size="small" border max-height="340">
          <el-table-column prop="asin" label="ASIN" width="120" />
          <el-table-column prop="title" label="商品" min-width="200" show-overflow-tooltip />
          <el-table-column v-for="p in profiles" :key="p.name" :label="p.label" width="120">
            <template #default="{ row }">{{ pct(row.scenarios?.[p.name]?.net_margin) }}</template>
          </el-table-column>
          <el-table-column label="结论" min-width="220" show-overflow-tooltip>
            <template #default="{ row }">{{ row.conclusion?.summary || row.conclusion?.note || '—' }}</template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- 运行记录 -->
    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">模拟运行记录（旁路，不覆盖正式成本）</h3></div>
      <div class="cb-card-body tight">
        <el-table :data="runs" size="small" border max-height="300">
          <el-table-column prop="id" label="#" width="60" />
          <el-table-column prop="asin" label="ASIN" width="120" />
          <el-table-column prop="title" label="商品" min-width="200" show-overflow-tooltip />
          <el-table-column prop="method" label="方法" width="130" />
          <el-table-column label="口径" width="110">
            <template #default="{ row }"><el-tag size="small" type="info">{{ row.value_type }}</el-tag></template>
          </el-table-column>
          <el-table-column label="门槛" width="90"><template #default="{ row }">{{ pct(row.threshold) }}</template></el-table-column>
          <el-table-column label="时间" width="150">
            <template #default="{ row }">{{ fmtTime(row.created_at) }}</template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- 改参数 -->
    <el-dialog v-model="dlgProfile" title="修改情景参数（生成新版本）" width="620px">
      <el-form label-position="top" size="small">
        <div class="row2">
          <el-form-item label="情景">
            <el-select v-model="pForm.name" style="width: 100%">
              <el-option v-for="p in profiles" :key="p.name" :label="`${p.label}（${p.name}）`" :value="p.name" />
            </el-select>
          </el-form-item>
          <el-form-item label="生效日期（可空 = 立即）"><el-input v-model="pForm.effective_date" placeholder="2026-12-01" /></el-form-item>
        </div>
        <el-form-item v-for="(label, key) in paramLabels" :key="key" :label="label">
          <el-input-number v-model="pForm.params[key]" :step="0.01" :precision="3" style="width: 200px" />
          <span class="hint" style="margin-left: 8px">当前 {{ pf(curProfile?.params?.[key]) }}</span>
        </el-form-item>
        <el-form-item label="变更原因（必填，进审计）"><el-input v-model="pForm.reason" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlgProfile = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/cost-control/scenarios', 'manage-scenarios')" size="small" type="primary" :loading="busy" @click="saveProfile">保存为新版本</el-button>
      </template>
    </el-dialog>

    <!-- 历史 -->
    <el-dialog v-model="dlgHist" title="情景参数版本历史" width="700px">
      <el-table :data="history" size="small" border max-height="420">
        <el-table-column prop="name" label="情景" width="120" />
        <el-table-column prop="version" label="版本" width="70" />
        <el-table-column prop="effective_from" label="生效时间" width="150">
          <template #default="{ row }">{{ fmtTime(row.effective_from) }}</template>
        </el-table-column>
        <el-table-column prop="reason" label="原因" min-width="200" show-overflow-tooltip />
      </el-table>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { scenarioApi, selectionApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const profiles = ref<any[]>([])
const paramLabels = ref<any>({})
const items = ref<any[]>([])
const itemId = ref<number | null>(null)
const threshold = ref(0.3)
const busy = ref(false)
const result = ref<any>(null)
const batch = ref<any>(null)
const runs = ref<any[]>([])
const history = ref<any[]>([])
const dlgProfile = ref(false)
const dlgHist = ref(false)

const pForm = reactive<any>({ name: 'BASELINE', effective_date: '', params: {}, reason: '' })

const curProfile = computed(() => profiles.value.find((p) => p.name === pForm.name))
const paramRows = computed(() => Object.entries(paramLabels.value).map(([k, v]) => ({ key: k, label: v })))

const pct = (v: any) => (v === null || v === undefined ? '—' : (Number(v) * 100).toFixed(1) + '%')
const pf = (v: any) => (v === null || v === undefined ? '—' : (Number(v) >= 0 ? '+' : '') + (Number(v) * 100).toFixed(1) + '%')
const money = (v: any) => (v === null || v === undefined ? '未知' : Number(v).toFixed(2))
const signed = (v: any) => (v === null || v === undefined ? '—' : (Number(v) >= 0 ? '+' : '') + (Number(v) * 100).toFixed(1) + '%')
const tone = (v: any) => (Number(v) > 0 ? 'up' : Number(v) < 0 ? 'down' : '')
const riskTone = (l: string) => (({ LOW: 'success', MEDIUM: 'warning', HIGH: 'danger' } as any)[String(l).toUpperCase()] || 'info')
const fmtTime = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 16) : '—')

async function loadProfiles() {
  const d = await scenarioApi.profiles()
  profiles.value = d.items || []
  paramLabels.value = d.items?.[0]?.param_labels || {}
  const base = profiles.value.find((p) => p.is_default) || profiles.value.find((p) => p.name === 'BASELINE') || profiles.value[0]
  if (base) { pForm.name = base.name; pForm.params = { ...base.params } }
}

async function loadRuns() {
  try {
    const d = await scenarioApi.runs({ limit: 20 })
    runs.value = d.items || []
  } catch { runs.value = [] }
}

async function loadHistory() {
  dlgHist.value = true
  try {
    const d = await scenarioApi.profileHistory({ limit: 60 })
    history.value = d.items || []
  } catch { history.value = [] }
}

async function loadItems() {
  const d = await selectionApi.items({ limit: 60 })
  items.value = d.items || []
  if (!itemId.value && items.value.length) itemId.value = items.value[0].id
}

async function doSimulate() {
  if (!itemId.value) return ElMessage.warning('请选择商品')
  busy.value = true
  try {
    result.value = await scenarioApi.simulate({ item_id: itemId.value, threshold: threshold.value })
    loadRuns()
  } catch (e: any) { ElMessage.error(e?.message || '模拟失败') }
  finally { busy.value = false }
}

async function doBatch() {
  busy.value = true
  try {
    const ids = items.value.slice(0, 20).map((i) => i.id)
    batch.value = await scenarioApi.simulateBatch({ item_ids: ids, threshold: threshold.value })
    ElMessage.success(`批量模拟完成：${batch.value?.count ?? ids.length} 个商品`)
    loadRuns()
  } catch (e: any) { ElMessage.error(e?.message || '批量模拟失败') }
  finally { busy.value = false }
}

async function saveProfile() {
  if (!pForm.reason) return ElMessage.warning('请填写变更原因')
  busy.value = true
  try {
    await scenarioApi.saveProfile({ name: pForm.name, params: pForm.params, reason: pForm.reason, effective_date: pForm.effective_date || null })
    ElMessage.success('已保存为新版本')
    dlgProfile.value = false
    loadProfiles()
  } catch (e: any) { ElMessage.error(e?.message || '保存失败') }
  finally { busy.value = false }
}

function loadAll() { loadProfiles(); loadRuns(); if (result.value) doSimulate() }
onMounted(async () => { await loadProfiles(); await loadItems(); await loadRuns() })
</script>

<style scoped>
.bar { display: flex; align-items: center; gap: 10px; margin: 16px 0 12px; flex-wrap: wrap; }
.bar .lbl { color: var(--cb-text-muted); font-size: 12.5px; }
.hint { color: var(--cb-text-muted); font-size: 12px; }
.up { color: #c0392b; }
.down { color: #1b7f4b; }
.results { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
@media (max-width: 1280px) { .results { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.sc-card { border: 1px solid var(--cb-border); border-radius: 12px; padding: 12px 14px; background: #fff; }
.sc-card.high { border-color: #f0c2c2; }
.sc-head { display: flex; justify-content: space-between; align-items: center; }
.sc-name { font-weight: 650; font-size: 13px; }
.sc-margin { font-size: 24px; font-weight: 700; letter-spacing: -0.6px; margin: 6px 0 2px; }
.sc-margin.bad { color: #c0392b; }
.sc-sub, .sc-delta { font-size: 11.5px; color: var(--cb-text-secondary); line-height: 1.7; }
.sc-assume { margin: 8px 0; display: flex; flex-wrap: wrap; gap: 4px; }
.chip { font-size: 11px; background: var(--cb-surface-2, #f4f5f7); border-radius: 6px; padding: 1px 6px; color: var(--cb-text-secondary); }
.sc-rec { font-size: 11.5px; color: var(--cb-text-muted); line-height: 1.6; border-top: 1px dashed var(--cb-border); padding-top: 6px; }
.note { color: var(--cb-text-muted); font-size: 12px; padding: 10px 0; }
.row2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
</style>
