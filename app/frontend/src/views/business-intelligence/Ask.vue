<template>
  <div class="cb-page ask-page">
    <PageHeader title="智能问数" description="自然语言经营数据查询。查询计划由确定性模板生成，SQL 经只读 + 组织隔离 + 表白名单校验后执行，结果直接来自数据库。">
      <template #actions>
        <el-button @click="loadQuick">刷新快捷问题</el-button>
        <el-button v-permission="buttonPermissionCode('/bi/ask', 'view-sql-trace')" type="primary" plain @click="showSql = !showSql">
          {{ showSql ? '隐藏' : '显示' }} SQL 追踪
        </el-button>
      </template>
    </PageHeader>

    <div class="ask-layout">
      <section class="cb-card chat">
        <div class="cb-card-head">
          <h3 class="cb-card-title">对话</h3>
          <el-button text size="small" @click="reset">新会话</el-button>
        </div>
        <div ref="scrollEl" class="chat-body">
          <div v-for="(t, i) in turns" :key="i" class="turn" :class="t.role">
            <div class="bubble">
              <div class="bubble-text">{{ t.content }}</div>
              <div v-if="t.meta" class="bubble-meta">{{ t.meta }}</div>
            </div>
          </div>
          <div v-if="!turns.length" class="chat-empty">
            <div class="cb-empty-title">试试这些问题</div>
            <div class="quick">
              <button v-for="q in quick" :key="q" class="quick-item" @click="ask(q)">{{ q }}</button>
            </div>
          </div>
          <div v-if="loading" class="turn assistant"><div class="bubble"><el-icon class="is-loading"><Loading /></el-icon> 正在查询数据库…</div></div>
        </div>
        <div class="chat-input">
          <el-input v-model="question" placeholder="例如：最近30天销量最高的商品有哪些？" @keyup.enter="ask()" clearable />
          <el-button type="primary" :loading="loading" @click="ask()">提问</el-button>
        </div>
      </section>

      <section class="result">
        <div class="cb-card" style="margin-bottom: 12px">
          <div class="cb-card-head">
            <h3 class="cb-card-title">查询结果</h3>
            <div class="result-head-right">
              <el-tag v-if="result" size="small" effect="plain">{{ result.intent?.intent }}</el-tag>
              <el-tag v-if="result" size="small" type="info" effect="plain">{{ result.row_count }} 行</el-tag>
            </div>
          </div>
          <div class="cb-card-body">
            <template v-if="result">
              <div v-if="!result.success" class="cb-hint danger">{{ result.error }}</div>
              <template v-else>
                <div v-if="result.answer" class="cb-hint info" style="margin-bottom: 12px">{{ result.answer }}</div>
                <div class="kv-row">
                  <span class="cb-muted">时间范围：</span>{{ result.parsed?.time_range?.label }}
                  <span class="cb-muted" style="margin-left: 16px">指标：</span>{{ result.metric_definition?.name || result.intent?.metric }}
                </div>
                <div v-if="result.metric_definition" class="cb-muted" style="font-size: 11.5px; margin-bottom: 10px">
                  口径：{{ result.metric_definition.formula }}
                </div>
                <EChart v-if="chartOption" :option="chartOption" :height="220" style="margin-bottom: 12px" />
                <el-table v-if="result.rows?.length" :data="result.rows" size="small" max-height="300" border>
                  <el-table-column v-for="c in result.columns" :key="c" :prop="c" :label="c" min-width="110" show-overflow-tooltip />
                </el-table>
                <EmptyState v-else title="查询结果为空" description="数据库中确实没有符合条件的数据，系统不会编造结果" />
              </template>
            </template>
            <EmptyState v-else title="还没有查询" description="在左侧输入问题，或点击快捷问题开始" />
          </div>
        </div>

        <div v-if="showSql && auth.has(buttonPermissionCode('/bi/ask', 'view-sql-trace'))" class="cb-card">
          <div class="cb-card-head"><h3 class="cb-card-title">查询计划与 SQL</h3>
            <el-tag size="small" type="warning" effect="plain">只读 · 组织隔离 · 行数上限</el-tag></div>
          <div class="cb-card-body">
            <pre class="cb-pre">{{ result?.sql || '—' }}</pre>
            <div style="margin-top: 10px">
              <div class="cb-muted" style="margin-bottom: 4px">查询计划</div>
              <pre class="cb-pre">{{ JSON.stringify(result?.query_plan || {}, null, 2) }}</pre>
            </div>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import PageHeader from '@/components/PageHeader.vue'
import EChart from '@/components/EChart.vue'
import EmptyState from '@/components/EmptyState.vue'
import { biApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const route = useRoute()
const question = ref('')
const loading = ref(false)
const quick = ref<string[]>([])
const turns = ref<{ role: 'user' | 'assistant'; content: string; meta?: string }[]>([])
const result = ref<any>(null)
const conversationId = ref<number | undefined>(undefined)
const showSql = ref(false)
const scrollEl = ref<HTMLElement>()

const chartOption = computed(() => {
  const r = result.value
  if (!r?.rows?.length) return null
  const rows = r.rows
  const first = rows[0]
  const labelKey = ['d', 'date', 'platform', 'product', 'sku', 'name'].find((k) => k in first)
  const valueKey = ['sales_amount', 'order_count', 'units_sold', 'value', 'available', 'gross_profit'].find((k) => k in first)
  if (!labelKey || !valueKey) return null
  const type = r.chart_type === 'line' ? 'line' : (r.chart_type === 'bar' || rows.length <= 12 ? 'bar' : 'bar')
  return {
    grid: { left: 72, right: 24, top: 16, bottom: 44 },
    tooltip: { trigger: 'axis' },
    xAxis: {
      type: 'category', data: rows.map((x: any) => x[labelKey]),
      axisLabel: { color: '#8b929e', fontSize: 10.5, rotate: rows.length > 6 ? 25 : 0 }
    },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#eef0f3' } }, axisLabel: { color: '#8b929e', fontSize: 10.5,
        formatter: (v: number) => (v >= 10000 ? `${(v / 10000).toFixed(0)}万` : String(v)) } },
    series: [{
      type, data: rows.map((x: any) => x[valueKey]),
      itemStyle: { color: '#3b5bdc', borderRadius: [3, 3, 0, 0] },
      lineStyle: { color: '#3b5bdc', width: 2 }, smooth: true, showSymbol: false
    }]
  }
})

async function scrollBottom() {
  await nextTick()
  if (scrollEl.value) scrollEl.value.scrollTop = scrollEl.value.scrollHeight
}

async function ask(q?: string) {
  const text = (q || question.value).trim()
  if (!text || loading.value) return
  turns.value.push({ role: 'user', content: text })
  question.value = ''
  loading.value = true
  await scrollBottom()
  try {
    const r = await biApi.ask(text, conversationId.value)
    result.value = r
    conversationId.value = r.conversation_id
    turns.value.push({
      role: 'assistant',
      content: r.answer || (r.success ? '已返回结果' : r.error),
      meta: `${r.intent?.intent} · ${r.row_count} 行 · ${r.parsed?.time_range?.label}`
    })
  } catch (e: any) {
    turns.value.push({ role: 'assistant', content: '查询失败：' + (e?.message || '未知错误') })
  } finally {
    loading.value = false
    await scrollBottom()
  }
}

function reset() {
  turns.value = []
  result.value = null
  conversationId.value = undefined
}

async function loadQuick() {
  quick.value = await biApi.quickQuestions()
}

onMounted(async () => {
  await loadQuick()
  // 支持从经营总览的「快捷问数」带参跳转：/bi/ask?q=...
  const q = route.query.q
  if (typeof q === 'string' && q.trim()) ask(q.trim())
})
</script>

<style scoped>
.ask-layout { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr); gap: 12px; }
.chat { display: flex; flex-direction: column; height: calc(100vh - 190px); }
.chat-body { flex: 1; overflow: auto; padding: 14px; background: #fbfbfc; }
.turn { display: flex; margin-bottom: 10px; }
.turn.user { justify-content: flex-end; }
.bubble {
  max-width: 86%; padding: 8px 12px; border-radius: 8px; font-size: 12.5px; line-height: 1.65;
  background: #fff; border: 1px solid var(--cb-border); color: var(--cb-text);
}
.turn.user .bubble { background: var(--cb-primary); color: #fff; border-color: var(--cb-primary); }
.bubble-meta { font-size: 10.5px; opacity: 0.7; margin-top: 4px; }
.chat-input { display: flex; gap: 8px; padding: 12px; border-top: 1px solid var(--cb-border); }
.chat-empty { padding: 20px 4px; }
.quick { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
.quick-item {
  border: 1px solid var(--cb-border); background: #fff; border-radius: 16px; padding: 6px 12px;
  font-size: 12px; color: var(--cb-text-secondary); cursor: pointer;
}
.quick-item:hover { border-color: var(--cb-primary); color: var(--cb-primary); background: var(--cb-primary-soft); }
.result-head-right { display: flex; gap: 6px; }
.kv-row { font-size: 12px; margin-bottom: 8px; }
@media (max-width: 1100px) {
  .ask-layout { grid-template-columns: 1fr; }
  .chat { height: 480px; }
}
</style>
