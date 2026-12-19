<template>
  <div class="cb-page">
    <PageHeader :title="`设计器 · ${dashboardName}`" description="拖拽调整卡片位置与尺寸，保存草稿后可发布。发布时保存布局快照并生成版本记录，编辑草稿不影响已发布版本。">
      <template #actions>
        <el-button @click="$router.push('/dashboards')">返回列表</el-button>
        <el-button v-permission="buttonPermissionCode('/dashboards', 'manage-dashboard')" @click="saveDraft" :loading="saving">保存草稿</el-button>
        <el-button v-permission="buttonPermissionCode('/dashboards', 'publish-dashboard')" type="primary" @click="publish" :loading="publishing">发布</el-button>
      </template>
    </PageHeader>

    <div class="designer">
      <aside class="cb-card panel">
        <div class="cb-card-head"><h3 class="cb-card-title">卡片解读 / 版本</h3></div>
        <div class="cb-card-body">
          <el-button size="small" :loading="describing" :disabled="!selectedIdx"
                     @click="describeSelected">
            生成选中卡片的解读
          </el-button>
          <div v-if="cardDescription" class="cb-hint info" style="margin-top: 8px">
            {{ cardDescription.description }}
          </div>
          <div v-if="cardDescription?.facts?.length" class="facts">
            <div v-for="(f, i) in cardDescription.facts" :key="i" class="fact">
              <span class="fact-label">{{ f.label }}</span>
              <span class="fact-value">{{ f.value }}</span>
              <span v-if="f.unit" class="cb-muted" style="font-size: 10.5px">{{ f.unit }}</span>
            </div>
          </div>
          <div v-if="cardDescription?.notice" class="cb-muted" style="margin-top: 8px; font-size: 10.5px">
            {{ cardDescription.notice }}
          </div>
        </div>
      </aside>

      <aside class="cb-card panel">
        <div class="cb-card-head"><h3 class="cb-card-title">组件面板</h3></div>
        <div class="cb-card-body">
          <div class="palette">
            <button v-permission="buttonPermissionCode('/dashboards', 'manage-dashboard')" v-for="c in cardTypes" :key="c.type" class="palette-item"
                    draggable="true"
                    @dragstart="onPaletteDragStart($event, c)"
                    @dragend="onDragEnd"
                    @click="addCard(c)">
              <el-icon><Grid /></el-icon>
              <span>{{ c.name }}</span>
              <el-icon class="add"><Plus /></el-icon>
            </button>
          </div>
          <div class="cb-hint" style="margin-top: 8px">
            把组件拖到画布即可新增；画布上的卡片可拖动排序。也可以直接点击组件追加到末尾。
          </div>

          <div class="nl-box">
            <div class="cb-muted" style="margin-bottom: 6px">自然语言编排</div>
            <el-input v-model="nlText" type="textarea" :rows="2" placeholder="例如：我想看销售额、订单量、销售趋势和平台对比" />
            <el-button v-permission="buttonPermissionCode('/dashboards', 'manage-dashboard')" size="small" type="primary" plain style="margin-top: 8px" :loading="planning" @click="planFromNL">
              AI 生成布局
            </el-button>
            <div v-if="planNote" class="cb-hint info" style="margin-top: 8px">{{ planNote }}</div>
          </div>
        </div>
      </aside>

      <section class="canvas-wrap">
        <div class="canvas-head">
          <div class="cb-muted">
            {{ cards.length }} 张卡片 · 每个卡片独立查询（并发上限 4），单卡失败不影响整屏
          </div>
          <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap">
            <el-select v-model="columns" size="small" style="width: 110px">
              <el-option label="6 列" :value="6" />
              <el-option label="8 列" :value="8" />
              <el-option label="12 列" :value="12" />
            </el-select>
            <el-button size="small" @click="runCards" :loading="running">刷新预览数据</el-button>
            <el-input-number v-model="days" :min="1" :max="90" size="small" controls-position="right" style="width: 100px" />
            <span class="cb-muted" style="font-size: 11.5px; align-self: center">天</span>
          </div>
        </div>

        <div class="canvas" :class="{ 'drop-active': dragOver }" :style="canvasStyle"
             @dragover.prevent="onCanvasDragOver"
             @dragleave="onCanvasDragLeave"
             @drop.prevent="onCanvasDrop">
          <div v-for="(card, idx) in cards" :key="idx" class="card-block cb-card"
               :class="{ 'dragging': dragIdx === idx, 'drop-before': dropTargetIdx === idx }"
               :style="blockStyle(card)"
               draggable="true"
               @dragstart="onCardDragStart($event, idx)"
               @dragover.prevent.stop="onCardDragOver($event, idx)"
               @drop.prevent.stop="onCardDrop(idx)"
               @dragend="onDragEnd"
               @click="selectedIdx = idx">
            <div class="block-head">
              <span class="block-title">{{ card.title || cardLabel(card.card_type) }}</span>
              <el-dropdown trigger="click" @command="(cmd:string)=>cardCommand(cmd, idx)">
                <el-icon class="block-menu"><MoreFilled /></el-icon>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="left">左移</el-dropdown-item>
                    <el-dropdown-item command="right">右移</el-dropdown-item>
                    <el-dropdown-item command="up">上移</el-dropdown-item>
                    <el-dropdown-item command="down">下移</el-dropdown-item>
                    <el-dropdown-item command="wide">加宽</el-dropdown-item>
                    <el-dropdown-item command="narrow">变窄</el-dropdown-item>
                    <el-dropdown-item command="remove" divided>移除</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </div>
            <div class="block-body">
              <template v-if="results[card.card_type]">
                <div v-if="!results[card.card_type].success" class="card-error">
                  查询失败：{{ results[card.card_type].error }}
                </div>
                <template v-else>
                  <div v-if="isMetric(card.card_type)" class="metric">
                    <div v-for="r in results[card.card_type].rows" :key="r.currency || 'v'" class="metric-item">
                      <div class="metric-value">{{ formatValue(r.value, card.card_type) }}</div>
                      <div class="metric-sub">{{ r.currency || '合计' }}</div>
                    </div>
                    <div v-if="!results[card.card_type].rows.length" class="cb-muted">无数据</div>
                  </div>
                  <el-table v-else-if="isTable(card.card_type)" :data="results[card.card_type].rows" size="small" max-height="160">
                    <el-table-column v-for="c in results[card.card_type].columns" :key="c" :prop="c" :label="c" min-width="90" show-overflow-tooltip />
                  </el-table>
                  <EChart v-else :option="chartFor(card.card_type, results[card.card_type])" :height="150" />
                </template>
              </template>
              <div v-else class="cb-muted" style="font-size: 11.5px">点击右上「刷新预览数据」加载真实数据</div>
            </div>
          </div>
          <div v-if="!cards.length" class="canvas-empty">
            <EmptyState title="画布为空" description="从左侧组件面板添加卡片，或用自然语言生成布局" />
          </div>
        </div>
      </section>

      <aside class="cb-card panel">
        <div class="cb-card-head"><h3 class="cb-card-title">属性配置</h3></div>
        <div class="cb-card-body">
          <template v-if="selectedIdx !== null && cards[selectedIdx]">
            <el-form label-position="top">
              <el-form-item label="标题">
                <el-input v-model="cards[selectedIdx].title" />
              </el-form-item>
              <el-form-item label="组件类型">
                <el-select v-model="cards[selectedIdx].card_type" style="width: 100%" @change="persist">
                  <el-option v-for="c in cardTypes" :key="c.type" :label="c.name" :value="c.type" />
                </el-select>
              </el-form-item>
              <div class="grid2">
                <el-form-item label="X"><el-input-number v-model="cards[selectedIdx].x" :min="0" :max="6" size="small" /></el-form-item>
                <el-form-item label="Y"><el-input-number v-model="cards[selectedIdx].y" :min="0" :max="40" size="small" /></el-form-item>
                <el-form-item label="宽（栅格）"><el-input-number v-model="cards[selectedIdx].w" :min="2" :max="12" size="small" /></el-form-item>
                <el-form-item label="高（栅格）"><el-input-number v-model="cards[selectedIdx].h" :min="2" :max="10" size="small" /></el-form-item>
              </div>
            </el-form>
          </template>
          <EmptyState v-else title="未选择卡片" description="点击画布中的卡片进行配置" />
        </div>
      </aside>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import EChart from '@/components/EChart.vue'
import EmptyState from '@/components/EmptyState.vue'
import { dashboardApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const route = useRoute()
const id = Number(route.params.id)
const dashboardName = ref('驾驶舱')
const cardTypes = ref<any[]>([])
const cards = ref<any[]>([])
const results = reactive<Record<string, any>>({})
const selectedIdx = ref<number | null>(null)
const days = ref(30)
const saving = ref(false)
const publishing = ref(false)
const running = ref(false)
const planning = ref(false)
const nlText = ref('')
const planNote = ref('')

// ---- 拖拽状态 ----
const columns = ref(12)              // 画布列数（可调 6 / 8 / 12）
const dragOver = ref(false)          // 指针是否在画布上
const dragIdx = ref<number | null>(null)       // 正在拖动的卡片下标
const dropTargetIdx = ref<number | null>(null) // 插入位置（落点之前的卡片下标）
const paletteType = ref<string | null>(null)   // 正在从组件库拖出的卡片类型

const describing = ref(false)
const cardDescription = ref<any>(null)

const ROW_H = 168
const COL_W = 92

const canvasStyle = computed(() => ({
  gridTemplateColumns: `repeat(${columns.value}, minmax(0, 1fr))`
}))

function blockStyle(card: any) {
  return {
    gridColumn: `${(card.x ?? 0) + 1} / span ${Math.max(1, Math.min(columns.value, card.w || 6))}`,
    minHeight: `${Math.max(120, (card.h || 4) * 44)}px`
  }
}

// ---- 组件库拖拽（新增）----
function onPaletteDragStart(event: DragEvent, c: any) {
  paletteType.value = c.type
  dragIdx.value = null
  dropTargetIdx.value = null
  event.dataTransfer?.setData('text/plain', c.type)
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'copy'
}
function onCanvasDragOver() { dragOver.value = true }
function onCanvasDragLeave() { dragOver.value = false }
function onCanvasDrop(event: DragEvent) {
  dragOver.value = false
  const type = paletteType.value || event.dataTransfer?.getData('text/plain')
  if (!type) return
  const c = cardTypes.value.find((x: any) => x.type === type)
  if (!c) return
  insertCard(type, dropTargetIdx.value ?? cards.value.length)
  paletteType.value = null
  dropTargetIdx.value = null
}

// ---- 卡片拖拽（排序）----
function onCardDragStart(event: DragEvent, idx: number) {
  dragIdx.value = idx
  dropTargetIdx.value = null
  event.dataTransfer?.setData('text/plain', String(idx))
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move'
}
function onCardDragOver(event: DragEvent, idx: number) {
  if (dragIdx.value === null) return
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect()
  // 落在卡片上半部分 → 插到它前面；下半部分 → 插到它后面。
  const after = event.clientY > rect.top + rect.height / 2
  dropTargetIdx.value = after ? idx + 1 : idx
}
function onCardDrop(targetIdx: number) {
  if (dragIdx.value === null) return
  const from = dragIdx.value
  let to = targetIdx
  if (from < to) to -= 1
  if (from !== to) {
    const [moved] = cards.value.splice(from, 1)
    cards.value.splice(to, 0, moved)
    selectedIdx.value = to
  }
  onDragEnd()
}
function onDragEnd() {
  dragIdx.value = null
  dropTargetIdx.value = null
  paletteType.value = null
  dragOver.value = false
}

function insertCard(type: string, at: number) {
  const c = cardTypes.value.find((x: any) => x.type === type)
  if (!c) return
  const w = Math.min(columns.value, 6)
  const card = { card_type: type, title: c.name, x: 0, y: 0, w, h: 4, config: {} }
  const idx = Math.max(0, Math.min(at, cards.value.length))
  cards.value.splice(idx, 0, card)
  selectedIdx.value = idx
  relayout()
}

/** 按当前列数重新排布：网格列数变了，旧坐标会错位，这里统一重排。 */
function relayout() {
  const cols = columns.value
  cards.value.forEach((card: any, i: number) => {
    card.w = Math.max(1, Math.min(cols, card.w || 6))
    card.x = (card.x ?? 0) % cols
    card.y = Math.floor(i / cols) * (card.h || 4)
  })
}
watch(columns, () => relayout())
function cardLabel(t: string) {
  return cardTypes.value.find((c) => c.type === t)?.name || t
}
const isMetric = (t: string) => ['sales_amount', 'order_count', 'inventory_stat'].includes(t)
const isTable = (t: string) => ['low_stock_table', 'sales_detail_table', 'product_rank'].includes(t)

function formatValue(v: any, type: string) {
  if (v === null || v === undefined) return '—'
  if (type === 'order_count') return Number(v).toLocaleString()
  return Number(v).toLocaleString(undefined, { maximumFractionDigits: 0 })
}

function chartFor(type: string, res: any) {
  const rows = res.rows || []
  const labelKey = ['d', 'name', 'platform', 'product', 'sku'].find((k) => rows[0] && k in rows[0]) || 'name'
  const valueKey = ['value', 'units', 'sales_amount', 'order_count', 'on_hand'].find((k) => rows[0] && k in rows[0]) || 'value'
  return {
    grid: { left: 44, right: 12, top: 12, bottom: 30 },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: rows.map((r: any) => r[labelKey]), axisLabel: { fontSize: 9.5, color: '#8b929e', rotate: rows.length > 6 ? 30 : 0 } },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#eef0f3' } }, axisLabel: { fontSize: 9.5, color: '#8b929e' } },
    series: [{
      type: type === 'sales_trend' ? 'line' : 'bar',
      data: rows.map((r: any) => r[valueKey]),
      smooth: true, showSymbol: false,
      itemStyle: { color: '#3b5bdb', borderRadius: [3, 3, 0, 0] },
      lineStyle: { color: '#3b5bdb', width: 2 }
    }]
  }
}

function addCard(c: any) {
  insertCard(c.type, cards.value.length)
}

function cardCommand(cmd: string, idx: number) {
  const c = cards.value[idx]
  if (cmd === 'remove') { cards.value.splice(idx, 1); selectedIdx.value = null; return }
  if (cmd === 'left') c.x = Math.max(0, (c.x || 0) - 1)
  if (cmd === 'right') c.x = Math.min(6, (c.x || 0) + 1)
  if (cmd === 'up') c.y = Math.max(0, (c.y || 0) - 1)
  if (cmd === 'down') c.y = (c.y || 0) + 1
  if (cmd === 'wide') c.w = Math.min(columns.value, (c.w || 6) + 2)
  if (cmd === 'narrow') c.w = Math.max(2, (c.w || 6) - 2)
}

function persist() { /* local state only until save */ }

async function planFromNL() {
  if (!nlText.value.trim()) return ElMessage.warning('请描述你想要的看板')
  planning.value = true
  try {
    const r = await dashboardApi.plan(nlText.value)
    cards.value = r.cards
    planNote.value = `AI 已按描述生成 ${r.count} 张卡片（确定性映射，非虚构数据）`
    selectedIdx.value = null
  } finally {
    planning.value = false
  }
}

async function saveDraft() {
  saving.value = true
  try {
    await dashboardApi.saveCards(id, cards.value)
    ElMessage.success('草稿已保存（不影响已发布版本）')
  } finally {
    saving.value = false
  }
}

async function publish() {
  publishing.value = true
  try {
    await dashboardApi.saveCards(id, cards.value)
    const snap = await dashboardApi.publish(id)
    ElMessage.success(`已发布 v${snap.version}，保存布局快照`)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '发布失败')
  } finally {
    publishing.value = false
  }
}

async function describeSelected() {
  if (selectedIdx.value === null) return
  const card = cards.value[selectedIdx.value]
  if (!card) return
  describing.value = true
  try {
    cardDescription.value = await dashboardApi.describeCard(card.card_type, days.value, card.config)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '生成解读失败')
    cardDescription.value = null
  } finally {
    describing.value = false
  }
}

async function runCards() {
  running.value = true
  try {
    const r = await dashboardApi.run(id, days.value)
    Object.keys(results).forEach((k) => delete results[k])
    for (const item of r.results || []) results[item.card_type] = item
    if (r.failed) ElMessage.warning(`${r.failed} 张卡片查询失败（已隔离，不影响其他卡片）`)
  } finally {
    running.value = false
  }
}

async function load() {
  cardTypes.value = await dashboardApi.cardTypes()
  const d = await dashboardApi.detail(id)
  dashboardName.value = d.dashboard.name
  cards.value = (d.dashboard.layout?.cards || d.cards.map((c: any) => ({
    card_type: c.card_type, title: c.title, x: c.position_x, y: c.position_y, w: c.width, h: c.height, config: c.config
  })))
}

onMounted(async () => {
  await load()
  runCards()
})
</script>

<style scoped>
.designer { display: grid; grid-template-columns: 232px minmax(0, 1fr) 256px; gap: 12px; align-items: start; }
.panel { position: sticky; top: 0; }
.palette { display: flex; flex-direction: column; gap: 6px; }
.palette-item {
  display: flex; align-items: center; gap: 8px; padding: 8px 10px; border: 1px solid var(--cb-border);
  background: #fff; border-radius: 6px; font-size: 12px; cursor: pointer; color: var(--cb-text);
}
.palette-item:hover { border-color: var(--cb-primary); background: var(--cb-primary-soft); }
.palette-item .add { margin-left: auto; color: var(--cb-text-muted); }
.nl-box { margin-top: 16px; border-top: 1px dashed var(--cb-border); padding-top: 12px; }
.canvas-wrap { min-width: 0; }
.canvas-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; gap: 10px; flex-wrap: wrap; }
.canvas {
  display: grid; gap: 8px;
  background: #fbfbfc; border: 1px dashed var(--cb-border-strong); border-radius: 8px; padding: 10px; min-height: 420px;
}
.canvas.drop-active { border-color: var(--cb-primary); background: var(--cb-primary-soft); }
.card-block { padding: 10px 12px; cursor: pointer; }
.card-block.dragging { opacity: 0.45; }
.card-block.drop-before { box-shadow: inset 0 3px 0 var(--cb-primary); }
.facts { margin-top: 8px; display: flex; flex-direction: column; gap: 3px; }
.fact { display: flex; align-items: baseline; gap: 6px; font-size: 11px; }
.fact-label { color: var(--cb-text-muted); min-width: 68px; }
.fact-value { font-weight: 600; font-variant-numeric: tabular-nums; }
.block-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 6px; }
.block-title { font-size: 12px; font-weight: 600; color: var(--cb-text-secondary); }
.block-menu { cursor: pointer; color: var(--cb-text-muted); }
.block-body { min-height: 60px; }
.card-error { color: var(--cb-danger); font-size: 11.5px; }
.metric { display: flex; gap: 24px; flex-wrap: wrap; }
.metric-value { font-size: 22px; font-weight: 600; font-variant-numeric: tabular-nums; }
.metric-sub { font-size: 10.5px; color: var(--cb-text-muted); }
.canvas-empty { grid-column: 1 / -1; }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 0 8px; }
@media (max-width: 1280px) {
  .designer { grid-template-columns: 1fr; }
  .panel { position: static; }
}
</style>
