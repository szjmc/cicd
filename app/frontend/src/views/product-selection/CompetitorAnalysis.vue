<template>
  <div class="cb-page competitor-page">
    <PageHeader
      title="竞品分析"
      description="基于本组织已存档的商品与历史快照，按站点、类目和币种比较售价、类目排名、公开购买量区间及样本内竞品。只读分析，不触发实时采集。"
    >
      <template #actions>
        <el-button size="small" :loading="loading" @click="loadAnalysis">刷新分析</el-button>
        <el-button size="small" @click="$router.push('/product-selection/workbench')">返回选品工作台</el-button>
      </template>
    </PageHeader>

    <el-alert class="notice" type="info" :closable="false" show-icon>
      <template #title>
        竞品数量只代表当前已存档样本，不是市场总量；公开购买量按来源区间展示，不是精确销量。价格仅在同币种内比较，历史快照不完整，也不会用区间差值推算日销量。
      </template>
    </el-alert>
    <el-alert v-if="report?.scope?.development_only" class="notice" type="warning" :closable="false" show-icon>
      本次结果包含 {{ report.scope.test_data_included_count }} 条测试/模拟商品，仅供开发验证，不可作为业务决策依据。
    </el-alert>
    <el-alert v-if="report?.scope?.truncated" class="notice" type="warning" :closable="false" show-icon>
      命中 {{ report.scope.candidate_count }} 条记录，本次最多返回 {{ report.scope.returned_count }} 条；请进一步缩小站点、类目或关键词范围。
    </el-alert>

    <section class="cb-card filter-card">
      <el-form class="filter-grid" label-position="top" @submit.prevent="loadAnalysis">
        <el-form-item label="站点">
          <el-select v-model="filters.market" filterable allow-create style="width: 150px">
            <el-option v-for="market in marketOptions" :key="market" :label="market" :value="market" />
          </el-select>
        </el-form-item>
        <el-form-item label="选品任务">
          <el-select v-model="filters.run_id" clearable filterable style="width: 240px" placeholder="全部已存商品">
            <el-option v-for="run in runs" :key="run.id" :label="`#${run.id} · ${run.name}`" :value="run.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="类目">
          <el-input v-model="filters.category" clearable style="width: 190px" placeholder="类目关键字，可留空" @keyup.enter="loadAnalysis" />
        </el-form-item>
        <el-form-item label="搜索商品">
          <el-input v-model="filters.keyword" clearable style="width: 240px" placeholder="ASIN / 标题 / 品牌" @keyup.enter="loadAnalysis" />
        </el-form-item>
        <el-form-item label="测试数据">
          <el-switch v-model="filters.include_test_data" active-text="包含" inactive-text="排除" />
        </el-form-item>
        <el-button type="primary" :loading="loading" @click="loadAnalysis">分析样本</el-button>
      </el-form>
      <div class="filter-foot">
        默认排除测试/模拟数据。开启“包含”后，结果会明确标记为开发数据；本模块不会调用 Amazon 或其他外部实时采集服务。
      </div>
    </section>

    <div class="cb-grid cols-4 stat-grid">
      <StatTile label="命中商品" :value="report?.scope?.candidate_count ?? 0" hint="按站点 + ASIN 去重后的已存样本" />
      <StatTile label="有可比售价" :value="priceCount" sub="价格未知的记录保持空值" />
      <StatTile label="有类目排名" :value="rankCount" sub="类目口径可能不同，不跨口径排序" />
      <StatTile label="历史快照" :value="snapshotCount" hint="每个商品最多分析最近 20 条快照" />
    </div>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">类目与币种价格带</h3>
        <span class="cb-muted">{{ categorySummaries.length }} 个样本分组</span>
      </div>
      <div v-if="categorySummaries.length" class="summary-grid">
        <article v-for="group in categorySummaries" :key="group.key" class="summary-card">
          <div class="summary-title">
            <b>{{ group.value.category || '未知类目' }}</b>
            <el-tag size="small" effect="plain">{{ group.value.currency || '币种未知' }}</el-tag>
          </div>
          <div class="summary-stat"><span>样本商品</span><b>{{ group.value.observed_listings_in_report_sample ?? 0 }}</b></div>
          <div class="summary-stat"><span>售价区间</span><b>{{ money(group.value.price_range?.min, group.value.currency) }} – {{ money(group.value.price_range?.max, group.value.currency) }}</b></div>
          <div class="summary-stat"><span>样本中位价</span><b>{{ money(group.value.price_range?.median, group.value.currency) }}</b></div>
          <div class="summary-stat"><span>有排名 / 购买量区间</span><b>{{ group.value.ranked_listing_count ?? 0 }} / {{ group.value.monthly_bought_range_coverage ?? 0 }}</b></div>
          <div class="muted">{{ group.value.scope_note || '仅统计当前筛选范围内的已存样本。' }}</div>
        </article>
      </div>
      <EmptyState v-else title="暂无可比较的类目样本" description="可换站点、放宽类目条件，或先在选品工作台导入已核实的商品记录。" />
    </section>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">已存商品与竞品样本</h3>
        <span class="cb-muted">{{ items.length }} 条显示 · 最多 500 条 / 次</span>
      </div>
      <div class="cb-card-body tight">
        <el-table
          v-loading="loading"
          :data="items"
          size="small"
          highlight-current-row
          row-key="item_id"
          @row-click="selectItem"
        >
          <el-table-column type="expand">
            <template #default="{ row }">
              <div class="expand-panel">
                <div class="expand-notes">
                  <span>同类同币种样本内其他 listing：<b>{{ row.competition?.observed_other_listings_in_saved_sample ?? 0 }}</b></span>
                  <span>最近快照：<b>{{ row.competition?.snapshot_history?.recent_snapshot_count ?? 0 }}</b></span>
                  <span>数据来源：<b>{{ row.source || row.data_source || '未知' }}</b></span>
                </div>
                <el-table :data="row.competition?.sample_competitors || []" size="small" empty-text="当前样本中没有其他可比 listing">
                  <el-table-column prop="asin" label="竞品 ASIN" width="150" />
                  <el-table-column prop="title" label="商品标题" min-width="260" show-overflow-tooltip />
                  <el-table-column label="售价" width="150">
                    <template #default="{ row: peer }">{{ money(peer.price, peer.currency) }}</template>
                  </el-table-column>
                  <el-table-column label="类目排名" width="180">
                    <template #default="{ row: peer }">{{ rankText(peer.rank, peer.rank_category || row.rank_category) }}</template>
                  </el-table-column>
                </el-table>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="商品 / ASIN" min-width="270">
            <template #default="{ row }">
              <b>{{ row.title || '标题未知' }}</b>
              <div class="muted">{{ row.asin }}<span v-if="row.brand"> · {{ row.brand }}</span></div>
            </template>
          </el-table-column>
          <el-table-column label="站点 / 类目" min-width="160">
            <template #default="{ row }">{{ row.market }} · {{ row.category || '类目未知' }}</template>
          </el-table-column>
          <el-table-column label="售价" width="145">
            <template #default="{ row }">{{ money(row.price, row.currency) }}</template>
          </el-table-column>
          <el-table-column label="公开购买量区间" width="170">
            <template #default="{ row }">
              <span>{{ boughtRange(row.monthly_bought) }}</span>
              <el-tooltip v-if="row.monthly_bought?.source_text" :content="row.monthly_bought.source_text" placement="top">
                <span class="info-dot">ⓘ</span>
              </el-tooltip>
            </template>
          </el-table-column>
          <el-table-column label="类目排名" min-width="165">
            <template #default="{ row }">{{ rankText(row.rank, row.rank_category) }}</template>
          </el-table-column>
          <el-table-column label="快照" width="80" align="right">
            <template #default="{ row }">{{ row.competition?.snapshot_history?.recent_snapshot_count ?? 0 }}</template>
          </el-table-column>
          <el-table-column label="采集时间" width="170">
            <template #default="{ row }">{{ formatDate(row.collected_at) }}</template>
          </el-table-column>
          <el-table-column label="数据标记" width="105">
            <template #default="{ row }">
              <el-tag v-if="row.contains_test_data" size="small" type="warning">测试数据</el-tag>
              <el-tag v-else size="small" type="success">已存记录</el-tag>
            </template>
          </el-table-column>
        </el-table>
        <EmptyState v-if="!loading && !items.length" title="没有匹配到商品" description="当前组织没有该站点/筛选条件下的已存竞品记录；模块不会用虚构数据补位。" />
      </div>
    </section>

    <section v-if="selectedItem" class="cb-grid cols-2 detail-grid">
      <section class="cb-card">
        <div class="cb-card-head">
          <h3 class="cb-card-title">价格与排名历史 · {{ selectedItem.asin }}</h3>
          <span class="cb-muted">{{ snapshots.length }} 条快照</span>
        </div>
        <div v-loading="snapshotLoading" class="chart-wrap">
          <EChart v-if="chartOption && snapshots.length" :option="chartOption" :height="300" />
          <EmptyState v-else-if="!snapshotLoading" title="暂无历史快照" description="只有当前商品的已存快照可用于查看历史，不会推断缺失日期的数据。" />
        </div>
        <div v-if="snapshotNotice" class="muted chart-note">{{ snapshotNotice }}</div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">当前商品证据</h3></div>
        <div class="evidence-body">
          <div class="evidence-title">{{ selectedItem.title || '标题未知' }}</div>
          <div class="muted">{{ selectedItem.asin }} · {{ selectedItem.brand || '品牌未知' }} · {{ selectedItem.market }} · {{ selectedItem.category || '类目未知' }}</div>
          <div class="evidence-grid">
            <div><span>当前售价</span><b>{{ money(selectedItem.price, selectedItem.currency) }}</b></div>
            <div><span>类目排名</span><b>{{ rankText(selectedItem.rank, selectedItem.rank_category) }}</b></div>
            <div><span>公开购买量区间</span><b>{{ boughtRange(selectedItem.monthly_bought) }}</b></div>
            <div><span>发货方式</span><b>{{ selectedItem.fulfillment || '未知' }}</b></div>
          </div>
          <el-divider />
          <div class="section-label">数据缺项</div>
          <div v-if="selectedItem.competition?.missing_metrics?.length" class="missing-list">
            <el-tag v-for="metric in selectedItem.competition.missing_metrics" :key="metric" size="small" type="warning" effect="plain">{{ metric }}</el-tag>
          </div>
          <div v-else class="muted">核心价格、排名和购买量区间字段均已记录；仍需人工核验来源与类目口径。</div>
          <el-alert class="detail-notice" type="info" :closable="false" show-icon>
            {{ selectedItem.competition?.snapshot_history?.note || '该历史最多包含最近 20 条已存快照，不代表完整历史。' }}
          </el-alert>
        </div>
      </section>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import EmptyState from '@/components/EmptyState.vue'
import EChart from '@/components/EChart.vue'
import { selectionApi } from '@/api'

const marketOptions = ['US', 'UK', 'CA', 'DE', 'JP', 'AU']
const runs = ref<any[]>([])
const filters = reactive({
  market: 'US',
  run_id: undefined as number | undefined,
  category: '',
  keyword: '',
  include_test_data: false,
})
const loading = ref(false)
const snapshotLoading = ref(false)
const report = ref<any>(null)
const items = ref<any[]>([])
const snapshots = ref<any[]>([])
const snapshotNotice = ref('')
const selectedItemId = ref<number | null>(null)

const selectedItem = computed(() => items.value.find((row) => row.item_id === selectedItemId.value) || null)
const categorySummaries = computed(() => Object.entries(report.value?.category_summary || {})
  .map(([key, value]) => ({ key, value: value as any })))
const priceCount = computed(() => items.value.filter((row) => row.price !== null && row.price !== undefined).length)
const rankCount = computed(() => items.value.filter((row) => row.rank !== null && row.rank !== undefined).length)
const snapshotCount = computed(() => items.value.reduce((total, row) =>
  total + Number(row.competition?.snapshot_history?.recent_snapshot_count || 0), 0))

const chartOption = computed(() => {
  if (!snapshots.value.length) return null
  const rows = [...snapshots.value].sort((a, b) => String(a.snapshot_date).localeCompare(String(b.snapshot_date)))
  return {
    color: ['#4776d0', '#ec8b35'],
    tooltip: { trigger: 'axis' },
    legend: { top: 0, data: ['售价', '类目排名'] },
    grid: { left: 54, right: 58, top: 38, bottom: 38 },
    xAxis: { type: 'category', data: rows.map((row) => String(row.snapshot_date || '').slice(0, 10)), axisLabel: { hideOverlap: true } },
    yAxis: [
      { type: 'value', name: selectedItem.value?.currency || '售价', scale: true },
      { type: 'value', name: '排名', inverse: true, min: 1, minInterval: 1 },
    ],
    series: [
      { name: '售价', type: 'line', smooth: true, connectNulls: false, data: rows.map((row) => row.price == null ? null : Number(row.price)) },
      { name: '类目排名', type: 'line', yAxisIndex: 1, smooth: false, connectNulls: false, data: rows.map((row) => row.rank == null ? null : Number(row.rank)) },
    ],
  }
})

function money(value: any, currency = ''): string {
  if (value === null || value === undefined || value === '') return '未知'
  const amount = Number(value)
  if (!Number.isFinite(amount)) return '未知'
  return `${amount.toLocaleString(undefined, { maximumFractionDigits: 2 })} ${currency || ''}`.trim()
}
function boughtRange(value: any): string {
  if (!value) return '未知'
  if (value.low == null && value.high == null) return value.source_text || '未知'
  return `${value.low == null ? '?' : Number(value.low).toLocaleString()}–${value.high == null ? '?' : Number(value.high).toLocaleString()}`
}
function rankText(rank: any, category: string | null | undefined): string {
  if (rank == null) return '未知'
  return `#${Number(rank).toLocaleString()}${category ? ` · ${category}` : ''}`
}
function formatDate(value: any): string {
  if (!value) return '未知'
  return String(value).replace('T', ' ').slice(0, 19)
}

async function loadRuns() {
  try { runs.value = await selectionApi.runs() } catch { runs.value = [] }
}
async function loadAnalysis() {
  loading.value = true
  try {
    const result = await selectionApi.competitionAnalysis({
      market: filters.market,
      run_id: filters.run_id,
      category: filters.category,
      keyword: filters.keyword,
      include_test_data: filters.include_test_data,
      max_items: 500,
    })
    report.value = result
    items.value = result.items || []
    selectedItemId.value = items.value[0]?.item_id ?? null
    if (items.value[0]) await loadSnapshots(items.value[0])
    else { snapshots.value = []; snapshotNotice.value = '' }
  } catch (error: any) {
    report.value = null
    items.value = []
    snapshots.value = []
    snapshotNotice.value = ''
    const message = error?.response?.data?.detail || error?.message || '竞品分析读取失败'
    ElMessage.error(message)
  } finally {
    loading.value = false
  }
}
async function loadSnapshots(row: any) {
  if (!row?.item_id) return
  selectedItemId.value = row.item_id
  snapshotLoading.value = true
  try {
    const result = await selectionApi.snapshots(row.item_id)
    snapshots.value = result.snapshots || []
    snapshotNotice.value = result.notice || ''
  } catch {
    snapshots.value = []
    snapshotNotice.value = '历史快照读取失败。'
  } finally {
    snapshotLoading.value = false
  }
}
function selectItem(row: any) { void loadSnapshots(row) }

async function initialize() {
  await Promise.all([loadRuns(), loadAnalysis()])
}
onMounted(() => { void initialize() })
</script>

<style scoped>
.competitor-page { min-width: 0; }
.notice { margin-bottom: 10px; }
.filter-card { padding: 14px 16px 10px; margin-bottom: 12px; }
.filter-grid { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 0 12px; }
.filter-grid :deep(.el-form-item) { margin: 0 0 8px; }
.filter-grid :deep(.el-form-item__label) { line-height: 20px; padding-bottom: 4px; }
.filter-foot { color: #778398; font-size: 12px; line-height: 1.5; }
.stat-grid { margin-bottom: 12px; }
.summary-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(245px, 1fr)); gap: 10px; padding: 12px; }
.summary-card { padding: 12px; border: 1px solid #e6eaf0; border-radius: 9px; background: linear-gradient(160deg, #fff, #f9fbff); }
.summary-title { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 10px; }
.summary-title b { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.summary-stat { display: flex; justify-content: space-between; gap: 10px; padding: 4px 0; font-size: 12px; color: #647084; }
.summary-stat b { color: #253147; text-align: right; }
.summary-card .muted { margin-top: 7px; font-size: 11px; line-height: 1.45; }
.expand-panel { padding: 8px 14px 12px; }
.expand-notes { display: flex; gap: 18px; flex-wrap: wrap; margin-bottom: 8px; color: #68758a; font-size: 12px; }
.expand-notes b { color: #263348; }
.muted { color: #8590a2; font-size: 11px; }
.info-dot { margin-left: 5px; color: #6080bb; cursor: help; }
.detail-grid { margin-top: 12px; }
.chart-wrap { min-height: 300px; padding: 8px 10px; }
.chart-note { padding: 0 16px 12px; }
.evidence-body { padding: 15px 17px; }
.evidence-title { margin-bottom: 5px; color: #1f2a3d; font-size: 16px; font-weight: 700; }
.evidence-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-top: 16px; }
.evidence-grid > div { display: flex; flex-direction: column; gap: 4px; padding: 10px; border: 1px solid #edf0f5; border-radius: 7px; }
.evidence-grid span { color: #8590a2; font-size: 11px; }
.evidence-grid b { color: #263348; font-size: 13px; }
.section-label { margin-bottom: 8px; font-size: 12px; font-weight: 700; }
.missing-list { display: flex; gap: 6px; flex-wrap: wrap; }
.detail-notice { margin-top: 14px; }
@media (max-width: 760px) {
  .filter-card { padding: 12px; }
  .filter-grid > * { width: 100% !important; }
  .filter-grid :deep(.el-select), .filter-grid :deep(.el-input) { width: 100% !important; }
  .evidence-grid { grid-template-columns: 1fr; }
}
</style>
