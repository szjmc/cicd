<template>
  <div class="cb-page">
    <PageHeader title="关税规则与计税"
      description="关税不是「拍一个百分比」：要按 HS 编码、原产国、目的国匹配规则，按 BASE → ADDITIONAL → 反倾销 → 反补贴 → 消费税 → VAT 的顺序算，每一步留痕。HS 未确认的报关档案不进正式成本；规则没匹配到就写「未知」，不按 0 处理。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/duty/*</el-tag>
        <el-tag size="small" type="warning">HS 未确认 → 不参与正式成本</el-tag>
      </template>
      <template #actions>
        <el-button v-permission="buttonPermissionCode('/cost-control/duty', 'save-duty-rule')" size="small" @click="dlgRule = true">新增关税规则</el-button>
        <el-button size="small" @click="loadAll">刷新</el-button>
      </template>
    </PageHeader>

    <div class="picker">
      <span class="lbl">当前商品</span>
      <el-select v-model="itemId" size="small" filterable style="width: 380px" @change="onItem">
        <el-option v-for="i in items" :key="i.id" :label="`#${i.id} ${i.asin} ${i.title}`" :value="i.id" />
      </el-select>
      <el-tag v-if="profile.found" size="small" type="success">HS {{ profile.profile?.hs_code }}（{{ profile.profile?.hs_confirmed ? '已确认' : '未确认' }}）</el-tag>
      <el-tag v-else size="small" type="danger">无报关档案</el-tag>
    </div>

    <!-- 报关档案 + 计税 -->
    <div class="grid">
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">报关档案</h3></div>
        <div class="cb-card-body">
          <el-form label-position="top" size="small">
            <div class="row2">
              <el-form-item label="HS 编码"><el-input v-model="pForm.hs_code" placeholder="如 8509.40" /></el-form-item>
              <el-form-item label="HS 已确认"><el-switch v-model="pForm.hs_confirmed" /></el-form-item>
            </div>
            <div class="row2">
              <el-form-item label="原产国"><el-input v-model="pForm.origin_country" placeholder="CN" /></el-form-item>
              <el-form-item label="目的国"><el-input v-model="pForm.dest_country" placeholder="US" /></el-form-item>
            </div>
            <div class="row3">
              <el-form-item label="申报价值"><el-input-number v-model="pForm.declared_value" :min="0" :step="1" style="width: 100%" /></el-form-item>
              <el-form-item label="币种"><el-input v-model="pForm.currency" /></el-form-item>
              <el-form-item label="重量 kg"><el-input-number v-model="pForm.weight_kg" :min="0" :step="0.01" style="width: 100%" /></el-form-item>
            </div>
            <el-form-item label="贸易术语"><el-input v-model="pForm.incoterm" placeholder="FOB / CIF" /></el-form-item>
            <el-button v-permission="buttonPermissionCode('/cost-control/duty', 'manage-duty')" type="primary" size="small" :loading="savingProfile" @click="saveProfile">保存档案</el-button>
            <el-button v-permission="buttonPermissionCode('/cost-control/duty', 'manage-duty')" size="small" :loading="calcBusy" @click="doCalc">按档案计税</el-button>
            <el-button v-permission="buttonPermissionCode('/cost-control/duty', 'manage-duty')" size="small" :loading="calcBusy" @click="doSimulate">只试算（不写正式）</el-button>
          </el-form>
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">最近一次计税结果</h3></div>
        <div class="cb-card-body">
          <template v-if="calc">
            <div class="calc-head">
              <div class="big">{{ calc.total_tax !== null ? Number(calc.total_tax).toFixed(2) : '未知' }}</div>
              <div class="sub">{{ calc.declared_currency }} · {{ calc.mode }} · {{ calc.status }}</div>
            </div>
            <div class="kv"><span>申报价值</span><b>{{ calc.declared_value }} {{ calc.declared_currency }}</b></div>
            <div class="kv"><span>关税</span><b>{{ num(calc.duty_amount) }}</b></div>
            <div class="kv"><span>其他税</span><b>{{ num(calc.other_tax_amount) }}</b></div>
            <div class="kv"><span>到岸成本</span><b>{{ calc.landed_cost === null ? '未提供采购/运费，不猜' : num(calc.landed_cost) }}</b></div>
            <el-table :data="calc.breakdown || []" size="small" border class="tbl">
              <el-table-column prop="duty_type" label="税种" width="110" />
              <el-table-column prop="basis" label="计税基础" width="130" />
              <el-table-column label="基数" width="80"><template #default="{ row }">{{ num(row.base_amount) }}</template></el-table-column>
              <el-table-column label="税率" width="80"><template #default="{ row }">{{ row.rate === null ? '—' : pct(row.rate) }}</template></el-table-column>
              <el-table-column label="税额" width="90"><template #default="{ row }">{{ num(row.amount) }}</template></el-table-column>
              <el-table-column label="依据" min-width="140" show-overflow-tooltip>
                <template #default="{ row }">{{ row.policy_title || row.note || '—' }}</template>
              </el-table-column>
            </el-table>
            <div class="note">{{ calc.status_note || '' }}</div>
          </template>
          <div v-else class="cb-empty">还没有计税记录，先保存档案再点「按档案计税」。</div>
        </div>
      </section>
    </div>

    <!-- 规则表 -->
    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">关税规则（按计算顺序）</h3>
        <span class="hint">{{ rules.length }} 条 · 默认顺序 {{ JSON.stringify(defaults.order || {}) }}</span>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="rules" size="small" border>
          <el-table-column prop="hs_code" label="HS" width="95" />
          <el-table-column prop="dest_country" label="目的国" width="70" />
          <el-table-column prop="origin_country" label="原产国" width="70">
            <template #default="{ row }">{{ row.origin_country || '不限' }}</template>
          </el-table-column>
          <el-table-column prop="duty_type" label="税种" width="100" />
          <el-table-column label="税率" width="75"><template #default="{ row }">{{ row.is_exempt ? '豁免' : pct(row.rate) }}</template></el-table-column>
          <el-table-column prop="basis" label="计税基础" width="125" />
          <el-table-column prop="calc_order" label="顺序" width="70" />
          <el-table-column prop="policy_title" label="政策依据" min-width="180" show-overflow-tooltip />
          <el-table-column prop="version" label="版本" width="70" />
          <el-table-column label="状态" width="85">
            <template #default="{ row }">
              <el-tag size="small" :type="row.status === 'ACTIVE' ? 'success' : 'info'">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="115" fixed="right">
            <template #default="{ row }">
              <el-button v-permission="buttonPermissionCode('/cost-control/duty', 'save-duty-rule')" v-if="row.status !== 'ACTIVE'" link type="primary" size="small" @click="approveRule(row)">启用</el-button>
              <el-button v-permission="buttonPermissionCode('/cost-control/duty', 'save-duty-rule')" v-if="row.status === 'ACTIVE'" link size="small" @click="revokeRule(row)">停用</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- 计算留痕 -->
    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">计税留痕（本商品）</h3></div>
      <div class="cb-card-body tight">
        <el-table :data="calcs" size="small" border>
          <el-table-column prop="id" label="#" width="60" />
          <el-table-column label="口径" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="row.mode === 'ACTUAL' ? 'success' : 'info'">{{ row.mode }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="hs_code" label="HS" width="100" />
          <el-table-column prop="dest_country" label="目的国" width="80" />
          <el-table-column label="申报价值" width="120"><template #default="{ row }">{{ row.declared_value }} {{ row.declared_currency }}</template></el-table-column>
          <el-table-column label="关税" width="90"><template #default="{ row }">{{ num(row.duty_amount) }}</template></el-table-column>
          <el-table-column label="合计税" width="90"><template #default="{ row }">{{ num(row.total_tax) }}</template></el-table-column>
          <el-table-column label="规则版本" min-width="160">
            <template #default="{ row }">{{ (row.rule_versions || []).map((r: any) => `#${r.rule_id}v${r.version}`).join(' ') || '—' }}</template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="row.status === 'OK' ? 'success' : 'warning'">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="时间" width="150">
            <template #default="{ row }">{{ fmtTime(row.computed_at) }}</template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- 新建规则 -->
    <el-dialog v-model="dlgRule" title="新增关税规则" width="600px">
      <el-form label-position="top" size="small">
        <div class="row3">
          <el-form-item label="HS 编码"><el-input v-model="rForm.hs_code" placeholder="8509.40" /></el-form-item>
          <el-form-item label="目的国"><el-input v-model="rForm.dest_country" placeholder="US" /></el-form-item>
          <el-form-item label="原产国（可空）"><el-input v-model="rForm.origin_country" placeholder="CN" /></el-form-item>
        </div>
        <div class="row3">
          <el-form-item label="税种">
            <el-select v-model="rForm.duty_type" style="width: 100%">
              <el-option v-for="t in dutyTypes" :key="t" :label="t" :value="t" />
            </el-select>
          </el-form-item>
          <el-form-item label="税率（0.075 = 7.5%）">
            <el-input-number v-model="rForm.rate" :min="0" :max="1" :step="0.005" style="width: 100%" />
          </el-form-item>
          <el-form-item label="计算顺序"><el-input-number v-model="rForm.calc_order" :min="1" :max="999" style="width: 100%" /></el-form-item>
        </div>
        <el-form-item label="计税基础">
          <el-select v-model="rForm.basis" style="width: 100%">
            <el-option v-for="b in Object.keys(defaults.basis || {})" :key="b" :label="b" :value="b" />
          </el-select>
        </el-form-item>
        <el-form-item label="政策依据（标题）"><el-input v-model="rForm.policy_title" /></el-form-item>
        <el-form-item label="豁免"><el-switch v-model="rForm.is_exempt" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlgRule = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/cost-control/duty', 'save-duty-rule')" size="small" type="primary" :loading="savingRule" @click="saveRule">保存并启用</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { dutyApi, selectionApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const items = ref<any[]>([])
const itemId = ref<number | null>(null)
const profile = ref<any>({})
const rules = ref<any[]>([])
const defaults = ref<any>({})
const calcs = ref<any[]>([])
const calc = ref<any>(null)
const dlgRule = ref(false)
const savingRule = ref(false)
const savingProfile = ref(false)
const calcBusy = ref(false)

const dutyTypes = ['BASE', 'ADDITIONAL', 'ANTIDUMPING', 'COUNTERVAILING', 'EXCISE', 'VAT']

const pForm = reactive<any>({ hs_code: '', hs_confirmed: false, origin_country: 'CN', dest_country: 'US', declared_value: null, currency: 'CNY', weight_kg: null, incoterm: 'FOB' })
const rForm = reactive<any>({ hs_code: '', dest_country: 'US', origin_country: null, duty_type: 'BASE', rate: 0.075, basis: 'CUSTOMS_VALUE', calc_order: 100, policy_title: '', is_exempt: false })

const num = (v: any) => (v === null || v === undefined ? '未知' : Number(v).toFixed(2))
const pct = (v: any) => (v === null || v === undefined ? '未知' : (Number(v) * 100).toFixed(2) + '%')
const fmtTime = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 16) : '—')

async function loadItems() {
  const d = await selectionApi.items({ limit: 60 })
  items.value = d.items || []
  if (!itemId.value && items.value.length) { itemId.value = items.value[0].id; onItem() }
}

async function loadRules() {
  const d = await dutyApi.rules({ limit: 100 })
  rules.value = d.items || []
  defaults.value = d.defaults || {}
}

async function onItem() {
  if (!itemId.value) return
  try {
    const [p, c] = await Promise.all([dutyApi.profiles(itemId.value), dutyApi.calculations({ item_id: itemId.value, limit: 20 })])
    profile.value = p || {}
    calcs.value = c.items || []
    calc.value = calcs.value[0] || null
    if (p?.found) {
      Object.assign(pForm, {
        hs_code: p.profile.hs_code || '', hs_confirmed: !!p.profile.hs_confirmed,
        origin_country: p.profile.origin_country || 'CN', dest_country: p.profile.dest_country || 'US',
        declared_value: p.profile.declared_value, currency: p.profile.currency || 'CNY',
        weight_kg: p.profile.weight_kg, incoterm: p.profile.incoterm || 'FOB'
      })
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '读取报关档案失败')
  }
}

async function saveProfile() {
  if (!itemId.value) return
  savingProfile.value = true
  try {
    await dutyApi.saveProfile({ item_id: itemId.value, ...pForm })
    ElMessage.success('报关档案已保存')
    onItem()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败')
  } finally { savingProfile.value = false }
}

async function doCalc() {
  calcBusy.value = true
  try {
    const r = await dutyApi.calculate({ item_id: itemId.value })
    calc.value = r
    ElMessage.success(`计税完成：合计税 ${num(r.total_tax)} ${r.declared_currency}`)
    onItem()
  } catch (e: any) {
    ElMessage.error(e?.message || '计税失败')
  } finally { calcBusy.value = false }
}

async function doSimulate() {
  calcBusy.value = true
  try {
    const r = await dutyApi.simulate({ item_id: itemId.value })
    calc.value = r
    ElMessage.info('试算结果（未写正式成本）')
  } catch (e: any) {
    ElMessage.error(e?.message || '试算失败')
  } finally { calcBusy.value = false }
}

async function saveRule() {
  if (!rForm.hs_code) return ElMessage.warning('请填写 HS 编码')
  savingRule.value = true
  try {
    await dutyApi.saveRule({ ...rForm, reason: rForm.policy_title || '演示：新增关税规则' })
    ElMessage.success('规则已保存')
    dlgRule.value = false
    loadRules()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败')
  } finally { savingRule.value = false }
}

async function approveRule(row: any) {
  try { await dutyApi.approveRule(row.id, '页面启用'); ElMessage.success('已启用'); loadRules() }
  catch (e: any) { ElMessage.error(e?.message || '启用失败') }
}

async function revokeRule(row: any) {
  try { await dutyApi.revokeRule(row.id, '页面停用'); ElMessage.success('已停用'); loadRules() }
  catch (e: any) { ElMessage.error(e?.message || '停用失败') }
}

function loadAll() { loadRules(); onItem() }

onMounted(async () => { await loadRules(); await loadItems() })
</script>

<style scoped>
.picker { display: flex; align-items: center; gap: 10px; margin-bottom: 14px; }
.picker .lbl { color: var(--cb-text-muted); font-size: 12.5px; }
.grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.1fr); gap: 16px; margin-bottom: 16px; }
@media (max-width: 1100px) { .grid { grid-template-columns: 1fr; } }
.row2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.row3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; }
.calc-head { display: flex; align-items: baseline; gap: 10px; margin-bottom: 10px; }
.calc-head .big { font-size: 26px; font-weight: 700; letter-spacing: -0.6px; }
.calc-head .sub { color: var(--cb-text-muted); font-size: 12px; }
.kv { display: flex; justify-content: space-between; font-size: 12.5px; padding: 4px 0; border-bottom: 1px dashed var(--cb-border); }
.kv span { color: var(--cb-text-muted); }
.tbl { margin-top: 10px; }
.note { color: var(--cb-text-muted); font-size: 12px; padding-top: 8px; }
.hint { color: var(--cb-text-muted); font-size: 12px; }
</style>
