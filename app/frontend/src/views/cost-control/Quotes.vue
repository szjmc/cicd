<template>
  <div class="cb-page">
    <PageHeader title="供应商报价与偏离审核"
      description="同一个商品，不同供应商报价口径不同（含税/不含税、含运/不含运、按件/按套、人民币/美元）。系统先标准化成可比单价，再与上一次基准报价比偏离：≤10% 常规、>10% 提示、>20% 关注、>40% 必须先填原因并经审核。原始报价只追加不覆盖。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/supplier-quotes/*</el-tag>
        <el-tag size="small" type="warning">原始报价不可覆盖</el-tag>
      </template>
      <template #actions>
        <el-button v-permission="buttonPermissionCode('/cost-control/quotes', 'review-quotes')" size="small" @click="dlgThreshold = true">偏离阈值</el-button>
        <el-button v-permission="buttonPermissionCode('/cost-control/quotes', 'review-quotes')" size="small" type="primary" @click="dlgQuote = true">录入新报价</el-button>
        <el-button size="small" @click="loadAll">刷新</el-button>
      </template>
    </PageHeader>

    <div class="picker">
      <span class="lbl">商品</span>
      <el-select v-model="itemId" size="small" filterable style="width: 380px" @change="loadQuotes">
        <el-option v-for="i in items" :key="i.id" :label="`#${i.id} ${i.asin} ${i.title}`" :value="i.id" />
      </el-select>
      <span class="thr">
        阈值：提示 {{ pct(tq.notice) }} · 关注 {{ pct(tq.watch) }} · 必须填原因 {{ pct(tq.block) }}
        <el-tag size="small" type="info">作用域 {{ (tq.applied || []).join('/') || 'GLOBAL' }}</el-tag>
      </span>
    </div>

    <div class="grid">
      <section class="cb-card cb-span">
        <div class="cb-card-head"><h3 class="cb-card-title">待审核的偏离</h3><span class="hint">{{ pending.length }} 条待处理</span></div>
        <div class="cb-card-body tight">
          <el-table :data="reviews" size="small" border>
            <el-table-column prop="id" label="#" width="58" />
            <el-table-column label="等级" width="100">
              <template #default="{ row }">
                <el-tag size="small" :type="levelTone(row.level)">{{ levelLabel(row.level) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="基准 → 新价" width="150">
              <template #default="{ row }">
                {{ row.baseline_price === null ? '无基准' : Number(row.baseline_price).toFixed(2) }}
                →
                <b>{{ Number(row.new_price).toFixed(2) }}</b>
              </template>
            </el-table-column>
            <el-table-column label="偏离" width="90">
              <template #default="{ row }">
                <span :class="{ bad: (row.deviation_rate || 0) >= (tq.watch || 0.2) }">{{ pct(row.deviation_rate) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="100">
              <template #default="{ row }">
                <el-tag size="small" :type="row.review_status === 'PENDING' ? 'warning' : row.review_status === 'APPROVED' ? 'success' : 'info'">
                  {{ row.review_status }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="150">
              <template #default="{ row }">
                <template v-if="row.review_status === 'PENDING'">
                  <el-button v-permission="buttonPermissionCode('/cost-control/quotes', 'review-quotes')" link type="primary" size="small" @click="openDecide(row, 'APPROVED')">通过</el-button>
                  <el-button v-permission="buttonPermissionCode('/cost-control/quotes', 'review-quotes')" link type="danger" size="small" @click="openDecide(row, 'REJECTED')">驳回</el-button>
                </template>
                <span v-else class="note">{{ row.review_note || '已处理' }}</span>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </section>

      <section class="cb-card cb-span">
        <div class="cb-card-head"><h3 class="cb-card-title">本商品报价历史（标准化后可比）</h3></div>
        <div class="cb-card-body tight">
          <el-table :data="quotes" size="small" border>
            <el-table-column prop="id" label="#" width="58" />
            <el-table-column prop="supplier_name" label="供应商" width="130" show-overflow-tooltip />
            <el-table-column label="原始报价" width="130">
              <template #default="{ row }">{{ Number(row.quote_amount).toFixed(2) }} {{ row.currency }}</template>
            </el-table-column>
            <el-table-column label="可比单价" width="110">
              <template #default="{ row }">
                <b>{{ row.normalized_unit_price === null ? '不可比' : Number(row.normalized_unit_price).toFixed(2) }}</b>
                <span class="unit" v-if="row.normalized_unit_price !== null">{{ row.normalization?.currency || row.currency }}</span>
              </template>
            </el-table-column>
            <el-table-column label="口径" min-width="170">
              <template #default="{ row }">
                <el-tag size="small" type="info">{{ row.tax_included ? '含税' : '未含税' }}</el-tag>
                <el-tag size="small" type="info">{{ row.freight_included ? '含运' : '未含运' }}</el-tag>
                <el-tag v-if="row.moq" size="small" type="info">MOQ {{ row.moq }}</el-tag>
                <div v-if="!row.comparable" class="note">{{ row.incomparable_reason }}</div>
              </template>
            </el-table-column>
            <el-table-column label="报价时间" width="150">
              <template #default="{ row }">{{ fmtTime(row.quoted_at) }}</template>
            </el-table-column>
          </el-table>
          <div class="note">{{ quoteNote }}</div>
        </div>
      </section>
    </div>

    <!-- 录入报价 -->
    <el-dialog v-model="dlgQuote" title="录入供应商报价" width="640px">
      <el-form label-position="top" size="small">
        <div class="row2">
          <el-form-item label="供应商名称"><el-input v-model="qForm.supplier_name" /></el-form-item>
          <el-form-item label="报价金额（原币，必填）"><el-input-number v-model="qForm.quote_amount" :min="0" :step="0.5" style="width: 100%" /></el-form-item>
        </div>
        <div class="row3">
          <el-form-item label="币种">
            <el-select v-model="qForm.currency" style="width: 100%">
              <el-option v-for="c in ['CNY', 'USD', 'EUR']" :key="c" :label="c" :value="c" />
            </el-select>
          </el-form-item>
          <el-form-item label="每套件数"><el-input-number v-model="qForm.set_pieces" :min="1" style="width: 100%" /></el-form-item>
          <el-form-item label="采购数量"><el-input-number v-model="qForm.purchase_qty" :min="1" :step="100" style="width: 100%" /></el-form-item>
        </div>
        <div class="row3">
          <el-form-item label="含税"><el-switch v-model="qForm.tax_included" /></el-form-item>
          <el-form-item label="含运费"><el-switch v-model="qForm.freight_included" /></el-form-item>
          <el-form-item label="单件运费（未含运时）"><el-input-number v-model="qForm.freight_per_unit" :min="0" :step="0.5" style="width: 100%" /></el-form-item>
        </div>
        <el-form-item label="MOQ"><el-input-number v-model="qForm.moq" :min="1" :step="50" style="width: 200px" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlgQuote = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/cost-control/quotes', 'review-quotes')" size="small" type="primary" :loading="saving" @click="submitQuote">提交（原始报价存档）</el-button>
      </template>
    </el-dialog>

    <!-- 审核 -->
    <el-dialog v-model="dlgDecide" :title="`${decideForm.result === 'APPROVED' ? '通过' : '驳回'}报价偏离 #${cur?.id || ''}`" width="520px">
      <el-form label-position="top" size="small">
        <el-form-item label="原因（≥block 阈值时必填）">
          <el-select v-model="decideForm.reason_code" clearable style="width: 100%" placeholder="选择原因">
            <el-option label="原材料涨价" value="RAW_MATERIAL_UP" />
            <el-option label="工艺/规格变更" value="SPEC_CHANGED" />
            <el-option label="供应商调价" value="SUPPLIER_ADJUST" />
            <el-option label="汇率影响" value="FX_IMPACT" />
            <el-option label="报价口径错误" value="WRONG_BASIS" />
          </el-select>
        </el-form-item>
        <el-form-item label="审核说明"><el-input v-model="decideForm.reviewer_note" type="textarea" :rows="2" /></el-form-item>
        <el-form-item label="通过后是否写入正式采购成本">
          <el-switch v-model="decideForm.apply_to_cost" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlgDecide = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/cost-control/quotes', 'review-quotes')" size="small" type="primary" :loading="saving" @click="doDecide">确认</el-button>
      </template>
    </el-dialog>

    <!-- 阈值 -->
    <el-dialog v-model="dlgThreshold" title="偏离阈值（写策略，不做常量）" width="520px">
      <el-form label-position="top" size="small">
        <div class="row3">
          <el-form-item label="提示"><el-input-number v-model="thForm.notice" :min="0" :max="1" :step="0.01" style="width: 100%" /></el-form-item>
          <el-form-item label="关注"><el-input-number v-model="thForm.watch" :min="0" :max="1" :step="0.01" style="width: 100%" /></el-form-item>
          <el-form-item label="必须填原因"><el-input-number v-model="thForm.block" :min="0" :max="1" :step="0.01" style="width: 100%" /></el-form-item>
        </div>
        <el-form-item label="变更原因（必填）"><el-input v-model="thForm.reason" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlgThreshold = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/cost-control/quotes', 'review-quotes')" size="small" type="primary" :loading="saving" @click="saveThreshold">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { quoteApi, selectionApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const items = ref<any[]>([])
const itemId = ref<number | null>(null)
const quotes = ref<any[]>([])
const reviews = ref<any[]>([])
const tq = ref<any>({})
const quoteNote = ref('')
const dlgQuote = ref(false)
const dlgDecide = ref(false)
const dlgThreshold = ref(false)
const saving = ref(false)
const cur = ref<any>(null)

const qForm = reactive<any>({ supplier_name: '', quote_amount: 0, currency: 'CNY', set_pieces: 1, purchase_qty: 500, tax_included: true, freight_included: false, freight_per_unit: null, moq: 300 })
const decideForm = reactive<any>({ result: 'APPROVED', reason_code: '', reviewer_note: '', apply_to_cost: false })
const thForm = reactive<any>({ notice: 0.1, watch: 0.2, block: 0.4, reason: '' })

const pending = computed(() => reviews.value.filter((r) => r.review_status === 'PENDING'))
const pct = (v: any) => (v === null || v === undefined ? '—' : (Number(v) * 100).toFixed(1) + '%')
const fmtTime = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 16) : '—')
const levelLabel = (l: string) => (({ NORMAL: '常规', NOTICE: '提示', WATCH: '关注', BLOCK: '必须审核' } as any)[l] || l)
const levelTone = (l: string) => (({ NORMAL: 'info', NOTICE: 'info', WATCH: 'warning', BLOCK: 'danger' } as any)[l] || 'info')

async function loadItems() {
  const d = await selectionApi.items({ limit: 60 })
  items.value = d.items || []
  if (!itemId.value && items.value.length) { itemId.value = items.value[0].id; loadQuotes() }
}

async function loadQuotes() {
  if (!itemId.value) return
  try {
    const d = await quoteApi.quotes({ item_id: itemId.value, limit: 30 })
    quotes.value = d.items || []
    quoteNote.value = d.note || ''
  } catch (e: any) { ElMessage.error(e?.message || '读取报价失败') }
}

async function loadReviews() {
  try {
    const d = await quoteApi.reviews({ limit: 50 })
    reviews.value = d.items || []
  } catch (e: any) { ElMessage.error(e?.message || '读取审核列表失败') }
}

async function loadThresholds() {
  try {
    const d = await quoteApi.thresholds()
    tq.value = d.quote || {}
    Object.assign(thForm, { notice: d.quote?.notice ?? 0.1, watch: d.quote?.watch ?? 0.2, block: d.quote?.block ?? 0.4, reason: '' })
  } catch { /* ignore */ }
}

async function submitQuote() {
  if (!itemId.value) return ElMessage.warning('请先选择商品')
  if (!qForm.quote_amount) return ElMessage.warning('报价金额必填')
  saving.value = true
  try {
    await quoteApi.submit({ item_id: itemId.value, ...qForm })
    ElMessage.success('原始报价已存档，偏离结果见右侧审核列表')
    dlgQuote.value = false
    loadQuotes(); loadReviews()
  } catch (e: any) { ElMessage.error(e?.message || '提交失败') }
  finally { saving.value = false }
}

function openDecide(row: any, result: string) {
  cur.value = row
  Object.assign(decideForm, { result, reason_code: '', reviewer_note: '', apply_to_cost: result === 'APPROVED' })
  dlgDecide.value = true
}

async function doDecide() {
  saving.value = true
  try {
    await quoteApi.decide(cur.value.id, { ...decideForm })
    ElMessage.success('审核已记录')
    dlgDecide.value = false
    loadReviews(); loadQuotes()
  } catch (e: any) { ElMessage.error(e?.message || '审核失败') }
  finally { saving.value = false }
}

async function saveThreshold() {
  if (!thForm.reason) return ElMessage.warning('请填写变更原因')
  saving.value = true
  try {
    await quoteApi.saveThresholds({ section: 'quote', values: { notice: thForm.notice, watch: thForm.watch, block: thForm.block, require_reason_from: thForm.block }, reason: thForm.reason })
    ElMessage.success('阈值已更新（新策略版本）')
    dlgThreshold.value = false
    loadThresholds()
  } catch (e: any) { ElMessage.error(e?.message || '保存失败') }
  finally { saving.value = false }
}

function loadAll() { loadQuotes(); loadReviews(); loadThresholds() }
onMounted(async () => { await loadThresholds(); await loadItems(); await loadReviews() })
</script>

<style scoped>
.picker { display: flex; align-items: center; gap: 12px; margin-bottom: 14px; flex-wrap: wrap; }
.picker .lbl { color: var(--cb-text-muted); font-size: 12.5px; }
.thr { font-size: 12px; color: var(--cb-text-secondary); display: flex; align-items: center; gap: 6px; }
.grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr); gap: 16px; }
@media (max-width: 1100px) { .grid { grid-template-columns: 1fr; } }
.row2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.row3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; }
.bad { color: #c0392b; font-weight: 650; }
.note { color: var(--cb-text-muted); font-size: 11.5px; padding: 4px 0; }
.unit { color: var(--cb-text-muted); font-size: 11px; margin-left: 2px; }
.hint { color: var(--cb-text-muted); font-size: 12px; }
</style>
