<template>
  <div class="cb-page">
    <PageHeader title="可信度闸门与阈值"
      description="同一份「分析报告」进来的信息可信度不同，能走到哪一步也不同。阈值不再写死在代码里，全部来自 credibility_rules（作用域 GLOBAL < SOURCE_TIER < EVENT_TYPE，多条命中取最严），改一次就是新版本，旧版本 SUPERSEDED，必填原因。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/cost-control/credibility-rules</el-tag>
        <el-tag size="small" type="warning">过闸 ≠ 可直接用：仍须审批</el-tag>
      </template>
      <template #actions>
        <el-button v-permission="buttonPermissionCode('/cost-control/credibility', 'manage-credibility')" size="small" @click="openCreate">新增规则</el-button>
        <el-button size="small" @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <div class="grid">
      <!-- 规则表 -->
      <section class="cb-card cb-span">
        <div class="cb-card-head">
          <h3 class="cb-card-title">现行生效阈值（按事件类型）</h3>
          <span class="hint">{{ rules.length }} 条规则</span>
        </div>
        <div class="cb-card-body tight">
          <div class="eff">
            <div v-for="(v, k) in effective" :key="k" class="eff-item">
              <div class="eff-k">{{ eventTypeLabel(String(k)) }}</div>
              <div class="eff-v">{{ Number(v).toFixed(2) }}</div>
            </div>
            <div v-if="!Object.keys(effective).length" class="cb-empty">暂无生效阈值</div>
          </div>

          <el-table :data="rules" size="small" border class="tbl">
            <el-table-column label="作用域" width="120">
              <template #default="{ row }">
                <el-tag size="small" :type="scopeTone(row.scope)">{{ scopeLabel(row.scope) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="键（事件类型 / 来源等级）" min-width="150">
              <template #default="{ row }">{{ row.scope_key || '—' }}</template>
            </el-table-column>
            <el-table-column label="阈值" width="80">
              <template #default="{ row }">{{ Number(row.gate).toFixed(2) }}</template>
            </el-table-column>
            <el-table-column label="需第二来源" width="100">
              <template #default="{ row }">
                <el-tag size="small" :type="row.second_source_required ? 'danger' : 'info'">
                  {{ row.second_source_required ? '需要' : '不需要' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="审批" width="90">
              <template #default="{ row }">
                <el-tag size="small" :type="row.approval_required ? 'warning' : 'info'">
                  {{ row.approval_required ? '必经' : '可免' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="version" label="版本" width="66" />
            <el-table-column label="状态" width="100">
              <template #default="{ row }">
                <el-tag size="small" :type="row.status === 'ACTIVE' ? 'success' : 'info'">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="reason" label="变更原因" min-width="150" show-overflow-tooltip />
            <el-table-column label="生效时间" width="150">
              <template #default="{ row }">{{ fmtTime(row.effective_from) }}</template>
            </el-table-column>
            <el-table-column label="操作" width="90" fixed="right">
              <template #default="{ row }">
                <el-button v-permission="buttonPermissionCode('/cost-control/credibility', 'view-risk-events')" link type="primary" size="small" @click="openHistory(row)">历史</el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </section>

      <!-- 判定器 -->
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">试算：这条信息过得了闸吗</h3></div>
        <div class="cb-card-body">
          <p class="tip">挑一条真实事件，用当前阈值判定它能不能进入正式参数层（阈值改了判定立刻变，不需要重启服务）。</p>
          <el-form label-position="top" size="small">
            <el-form-item label="事件">
              <el-select v-model="form.event_id" filterable style="width: 100%" placeholder="选择事件">
                <el-option v-for="e in events" :key="e.id" :label="`#${e.id} ${eventTypeLabel(e.event_type)} · ${e.object_name || e.change_text || ''}`" :value="e.id" />
              </el-select>
            </el-form-item>
            <el-button v-permission="buttonPermissionCode('/cost-control/credibility', 'view-risk-events')" type="primary" size="small" :loading="evaluating" @click="doEvaluate">判定这条事件</el-button>
            <el-button v-if="curEvent" v-permission="buttonPermissionCode('/cost-control/credibility', 'view-risk-events')" size="small" @click="judgeAgain">按当前阈值重新判定</el-button>
          </el-form>

          <div v-if="verdict" class="verdict" :class="verdict.blocked_reasons?.length ? 'blocked' : 'ok'">
            <div class="v-title">
              {{ (verdict.blocked_reasons || []).length ? '拦截：不能进入正式成本参数' : '过闸：可进入 ACTUAL 待审批层' }}
            </div>
            <div class="v-row">阈值 <b>{{ Number(verdict.gate ?? 0).toFixed(2) }}</b>
              · 实际可信度 <b>{{ Number(verdict.credibility ?? 0).toFixed(2) }}</b>
              · 口径 <el-tag size="small" :type="verdict.value_type === 'ACTUAL' ? 'success' : 'info'">{{ verdict.value_type }}</el-tag></div>
            <div class="v-row">命中规则：
              <span v-for="r in verdict.applied_rules || []" :key="r.id" class="rule-chip">
                {{ scopeLabel(r.scope) }}{{ r.scope_key ? ' / ' + r.scope_key : '' }} = {{ Number(r.gate).toFixed(2) }}（v{{ r.version }}）
              </span>
            </div>
            <div class="v-row" v-if="verdict.second_source_required">要求第二来源（本事件可信度已按来源等级计算）</div>
            <div class="v-row" v-if="(verdict.blocked_reasons || []).length">
              拦截原因：{{ verdict.blocked_reasons.join('；') }}
            </div>
            <div class="v-row">{{ verdict.note }}</div>
          </div>
        </div>
      </section>
    </div>

    <!-- 新建规则 -->
    <el-dialog v-model="dlg" title="修改阈值（生成新版本）" width="520px">
      <el-form label-position="top" size="small">
        <el-form-item label="作用域">
          <el-radio-group v-model="edit.scope">
            <el-radio value="GLOBAL">全局</el-radio>
            <el-radio value="EVENT_TYPE">按事件类型</el-radio>
            <el-radio value="SOURCE_TIER">按来源等级</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="edit.scope !== 'GLOBAL'" label="键">
          <el-select v-if="edit.scope === 'EVENT_TYPE'" v-model="edit.scope_key" style="width: 100%">
            <el-option v-for="t in eventTypes" :key="t" :label="eventTypeLabel(t)" :value="t" />
          </el-select>
          <el-select v-else v-model="edit.scope_key" style="width: 100%">
            <el-option v-for="s in ['S5','S4','S3','S2','S1']" :key="s" :label="s" :value="s" />
          </el-select>
        </el-form-item>
        <el-form-item label="阈值（0–1，越大越严）">
          <el-input-number v-model="edit.gate" :min="0" :max="1" :step="0.05" style="width: 100%" />
        </el-form-item>
        <el-form-item label="是否要求第二来源">
          <el-switch v-model="edit.second_source_required" />
        </el-form-item>
        <el-form-item label="变更原因（必填，写进审计）">
          <el-input v-model="edit.reason" type="textarea" :rows="2" placeholder="例如：汇率波动加大，闸门从 0.60 提到 0.75" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlg = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/cost-control/credibility', 'manage-credibility')" size="small" type="primary" :loading="saving" @click="save">保存为新版本</el-button>
      </template>
    </el-dialog>

    <!-- 历史 -->
    <el-dialog v-model="histDlg" :title="`阈值历史：${histKey}`" width="640px">
      <el-table :data="history" size="small" border>
        <el-table-column prop="version" label="版本" width="70" />
        <el-table-column label="阈值" width="90">
          <template #default="{ row }">{{ Number(row.gate).toFixed(2) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'ACTIVE' ? 'success' : 'info'">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="reason" label="原因" min-width="160" show-overflow-tooltip />
        <el-table-column label="生效时间" width="150">
          <template #default="{ row }">{{ fmtTime(row.effective_from) }}</template>
        </el-table-column>
        <el-table-column prop="superseded_by" label="被谁取代" width="100" />
      </el-table>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { apiGet } from '@/api/http'
import { costApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const rules = ref<any[]>([])
const effective = ref<any>({})
const history = ref<any[]>([])
const histDlg = ref(false)
const histKey = ref('')
const dlg = ref(false)
const saving = ref(false)
const evaluating = ref(false)
const verdict = ref<any>(null)

const eventTypes = ['TARIFF', 'LOGISTICS_RATE', 'RAW_MATERIAL', 'FX', 'SUPPLIER_PRICE', 'PLATFORM_FEE']

const events = ref<any[]>([])
const curEvent = ref<any>(null)
const form = reactive<any>({ event_id: null })
const edit = reactive<any>({ scope: 'EVENT_TYPE', scope_key: 'TARIFF', gate: 0.85, second_source_required: false, reason: '' })

const eventTypeLabel = (t: string) => (({
  TARIFF: '关税 / 贸易政策', LOGISTICS_RATE: '物流报价', RAW_MATERIAL: '原材料价格',
  FX: '汇率', SUPPLIER_PRICE: '供应商报价', PLATFORM_FEE: '平台费用'
} as any)[t] || t)
const scopeLabel = (s: string) => (({ GLOBAL: '全局', EVENT_TYPE: '事件类型', SOURCE_TIER: '来源等级' } as any)[s] || s)
const scopeTone = (s: string) => (({ GLOBAL: 'info', EVENT_TYPE: 'warning', SOURCE_TIER: 'success' } as any)[s] || 'info')
const fmtTime = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 16) : '—')

async function load() {
  try {
    const d = await costApi.rules()
    rules.value = d.items || []
    effective.value = d.effective || {}
  } catch (e: any) {
    ElMessage.error(e?.message || '读取阈值失败')
  }
}

function openCreate() {
  Object.assign(edit, { scope: 'EVENT_TYPE', scope_key: 'TARIFF', gate: 0.85, second_source_required: false, reason: '' })
  dlg.value = true
}

async function save() {
  if (!edit.reason || edit.reason.length < 2) return ElMessage.warning('请填写变更原因')
  saving.value = true
  try {
    await costApi.saveRule({
      scope: edit.scope,
      scope_key: edit.scope === 'GLOBAL' ? null : edit.scope_key,
      gate: edit.gate,
      second_source_required: edit.second_source_required,
      reason: edit.reason
    })
    ElMessage.success('已保存为新版本，旧版本标记 SUPERSEDED')
    dlg.value = false
    load()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function loadEvents() {
  try {
    const d = await apiGet<any>('/risk-events?limit=30')
    events.value = d.items || []
    if (!form.event_id && events.value.length) {
      form.event_id = events.value[0].id
      curEvent.value = events.value[0]
    }
  } catch { events.value = [] }
}

async function doEvaluate() {
  if (!form.event_id) return ElMessage.warning('请选择事件')
  evaluating.value = true
  curEvent.value = events.value.find((e) => e.id === form.event_id) || curEvent.value
  try {
    verdict.value = await costApi.evaluate({ event_id: Number(form.event_id) })
  } catch (e: any) {
    ElMessage.error(e?.message || '判定失败')
  } finally {
    evaluating.value = false
  }
}

async function openHistory(row: any) {
  histKey.value = `${scopeLabel(row.scope)} / ${row.scope_key || '全局'}`
  histDlg.value = true
  try {
    const d = await costApi.ruleHistory({ scope: row.scope, scope_key: row.scope_key || undefined })
    history.value = d.items || []
  } catch {
    history.value = []
  }
}

const judgeAgain = () => doEvaluate()

onMounted(() => { load(); loadEvents() })
</script>

<style scoped>
.grid { display: grid; grid-template-columns: minmax(0, 1.55fr) minmax(0, 1fr); gap: 16px; }
@media (max-width: 1100px) { .grid { grid-template-columns: 1fr; } }
.hint { color: var(--cb-text-muted); font-size: 12px; }
.eff { display: flex; flex-wrap: wrap; gap: 10px; padding: 10px 0 14px; }
.eff-item { border: 1px solid var(--cb-border); border-radius: 10px; padding: 8px 12px; min-width: 96px; background: var(--cb-surface-2, #fafafa); }
.eff-k { font-size: 11.5px; color: var(--cb-text-muted); }
.eff-v { font-size: 18px; font-weight: 700; letter-spacing: -0.4px; }
.tbl { margin-top: 4px; }
.verdict { margin-top: 14px; border-radius: 10px; padding: 12px 14px; font-size: 12.5px; line-height: 1.8; border: 1px solid; }
.verdict.ok { border-color: #b7e0c2; background: #f2fbf5; }
.verdict.blocked { border-color: #f3c9c9; background: #fdf5f5; }
.v-title { font-weight: 650; margin-bottom: 4px; }
.v-row { color: var(--cb-text-secondary); }
.tip { color: var(--cb-text-muted); font-size: 12px; line-height: 1.7; margin: 0 0 12px; }
.rule-chip { display: inline-block; font-size: 11.5px; background: var(--cb-surface-2, #f4f5f7); border-radius: 6px; padding: 1px 6px; margin-right: 4px; }
</style>
