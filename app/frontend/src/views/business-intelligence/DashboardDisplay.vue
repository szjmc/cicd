<template>
  <div class="display">
    <header class="display-head">
      <div class="left">
        <span class="title">{{ name }}</span>
        <span class="badge">已发布 v{{ version }}</span>
      </div>
      <div class="right">
        <el-radio-group v-model="days" size="small" @change="load">
          <el-radio-button :value="7">7 天</el-radio-button>
          <el-radio-button :value="30">30 天</el-radio-button>
          <el-radio-button :value="90">90 天</el-radio-button>
        </el-radio-group>
        <span class="ts" v-if="refreshed">更新于 {{ refreshed }}</span>
        <el-select v-model="refreshSec" size="small" style="width: 110px" @change="restartTimer">
          <el-option label="手动刷新" :value="0" />
          <el-option label="每 30 秒" :value="30" />
          <el-option label="每 60 秒" :value="60" />
          <el-option label="每 5 分钟" :value="300" />
        </el-select>
        <el-button size="small" @click="load">刷新</el-button>
        <el-button size="small" @click="versionDialog = true">版本 / 回退</el-button>
        <el-button size="small" text @click="$router.push('/dashboards')">退出大屏</el-button>
      </div>
    </header>

    <div v-if="error" class="error-box">{{ error }}</div>

    <div class="display-grid">
      <div v-for="card in cards" :key="card.card_type" class="display-card"
           :style="{ gridColumn: `span ${Math.min(12, card.w || 6)}` }">
        <div class="dc-head">{{ card.title }}</div>
        <div class="dc-body">
          <template v-if="results[card.card_type]">
            <div v-if="!results[card.card_type].success" class="dc-error">该卡片查询失败：{{ results[card.card_type].error }}</div>
            <template v-else>
              <div v-if="isMetric(card.card_type)" class="metrics">
                <div v-for="r in results[card.card_type].rows" :key="r.currency || 'v'" class="metric">
                  <div class="mv">{{ Number(r.value).toLocaleString() }}</div>
                  <div class="ms">{{ r.currency || '合计' }}</div>
                </div>
                <div v-if="!results[card.card_type].rows.length" class="ms">无数据</div>
              </div>
              <div v-else-if="card.card_type.includes('table')" class="dc-table">
                <table>
                  <thead><tr><th v-for="c in results[card.card_type].columns" :key="c">{{ c }}</th></tr></thead>
                  <tbody>
                    <tr v-for="(row, i) in results[card.card_type].rows.slice(0, 8)" :key="i">
                      <td v-for="c in results[card.card_type].columns" :key="c">{{ row[c] }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <EChart v-else :option="chartFor(card.card_type, results[card.card_type])" :height="190" />
            </template>
          </template>
          <div v-else class="ms">加载中…</div>
        </div>
      </div>
    </div>

    <el-dialog v-model="versionDialog" title="发布版本与回退" width="480px">
      <el-table :data="versions" size="small" v-loading="loadingVersions">
        <el-table-column prop="version" label="版本" width="80" />
        <el-table-column prop="card_count" label="卡片数" width="80" align="right" />
        <el-table-column label="发布时间" min-width="160">
          <template #default="{ row }">{{ row.published_at || '—' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="100" align="right">
          <template #default="{ row }">
            <el-button v-permission="buttonPermissionCode('/dashboards', 'publish-dashboard')" link size="small" :disabled="row.is_current" @click="revert(row.version)">
              回退
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div class="cb-hint info" style="margin-top: 10px">
        回退会生成新的版本号，历史版本不会被覆盖；草稿内容不受影响。
      </div>
    </el-dialog>

    <footer class="display-foot">
      <span>数据来源：PostgreSQL 业务库实时查询 · 金额按币种分列，不跨币种合并</span>
      <span v-if="failed">部分卡片失败：{{ failed }} 张（单卡失败不影响整屏）</span>
    </footer>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import EChart from '@/components/EChart.vue'
import { dashboardApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const route = useRoute()
const id = Number(route.params.id)
const cards = ref<any[]>([])
const results = reactive<Record<string, any>>({})
const name = ref('')
const version = ref(1)
const days = ref(30)
const failed = ref(0)
const error = ref('')
const refreshed = ref('')
const refreshSec = ref(60)
const versionDialog = ref(false)
const versions = ref<any[]>([])
const loadingVersions = ref(false)
let timer: number | undefined

const isMetric = (t: string) => ['sales_amount', 'order_count', 'inventory_stat'].includes(t)

function chartFor(type: string, res: any) {
  const rows = res.rows || []
  const labelKey = ['d', 'name', 'platform', 'product', 'sku'].find((k) => rows[0] && k in rows[0]) || 'name'
  const valueKey = ['value', 'units', 'sales_amount', 'order_count', 'on_hand'].find((k) => rows[0] && k in rows[0]) || 'value'
  return {
    grid: { left: 50, right: 16, top: 16, bottom: 36 },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: rows.map((r: any) => r[labelKey]), axisLabel: { fontSize: 10, color: '#8b929e', rotate: rows.length > 6 ? 30 : 0 } },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#eef0f3' } }, axisLabel: { fontSize: 10, color: '#8b929e' } },
    series: [{
      type: type === 'sales_trend' ? 'line' : 'bar', data: rows.map((r: any) => r[valueKey]),
      smooth: true, showSymbol: false,
      itemStyle: { color: '#3b5bdb', borderRadius: [3, 3, 0, 0] }, lineStyle: { color: '#3b5bdb', width: 2 }
    }]
  }
}

async function load() {
  error.value = ''
  try {
    const r = await dashboardApi.display(id, days.value)
    name.value = r.dashboard.name
    version.value = r.dashboard.version
    cards.value = r.layout || []
    Object.keys(results).forEach((k) => delete results[k])
    for (const item of r.results || []) results[item.card_type] = item
    failed.value = r.failed || 0
    refreshed.value = new Date().toLocaleTimeString()
  } catch (e: any) {
    error.value = e?.response?.data?.message || '加载失败'
  }
}

function restartTimer() {
  if (timer) { clearInterval(timer); timer = undefined }
  if (refreshSec.value > 0) timer = window.setInterval(load, refreshSec.value * 1000)
}

async function loadVersions() {
  loadingVersions.value = true
  try {
    versions.value = await dashboardApi.versions(id)
  } catch {
    versions.value = []
  } finally {
    loadingVersions.value = false
  }
}

async function revert(version: number) {
  try {
    await dashboardApi.revertVersion(id, version)
    ElMessage.success(`已回退到 v${version}`)
    versionDialog.value = false
    await load()
    await loadVersions()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '回退失败')
  }
}

onMounted(() => {
  load()
  restartTimer()
  loadVersions()
})
onBeforeUnmount(() => timer && clearInterval(timer))
</script>

<style scoped>
.display { min-height: 100vh; background: #f5f6f8; padding: 12px 16px 20px; }
.display-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 12px; flex-wrap: wrap; }
.display-head .left { display: flex; align-items: center; gap: 10px; }
.display-head .title { font-size: 17px; font-weight: 600; }
.badge { font-size: 11px; background: #e7f4ec; color: #1f9d55; border-radius: 4px; padding: 2px 7px; }
.display-head .right { display: flex; align-items: center; gap: 10px; }
.ts { font-size: 11.5px; color: var(--cb-text-muted); }
.error-box { background: #fdf3f3; border: 1px solid #f3d3d3; color: #9b2c2c; padding: 10px 14px; border-radius: 6px; margin-bottom: 12px; }
.display-grid { display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); gap: 12px; }
.display-card { background: #fff; border: 1px solid var(--cb-border); border-radius: 8px; padding: 12px 14px; min-width: 0; }
.dc-head { font-size: 12.5px; font-weight: 600; color: var(--cb-text-secondary); margin-bottom: 8px; }
.metrics { display: flex; gap: 32px; flex-wrap: wrap; }
.mv { font-size: 30px; font-weight: 600; letter-spacing: -0.6px; font-variant-numeric: tabular-nums; }
.ms { font-size: 11px; color: var(--cb-text-muted); }
.dc-error { color: var(--cb-danger); font-size: 12px; }
.dc-table { max-height: 200px; overflow: auto; }
.dc-table table { width: 100%; border-collapse: collapse; font-size: 11.5px; }
.dc-table th, .dc-table td { text-align: left; padding: 5px 8px; border-bottom: 1px solid var(--cb-border); white-space: nowrap; }
.dc-table th { color: var(--cb-text-muted); font-weight: 500; background: #fafbfd; }
.display-foot { margin-top: 14px; display: flex; justify-content: space-between; font-size: 11px; color: var(--cb-text-muted); flex-wrap: wrap; gap: 8px; }
@media (max-width: 900px) {
  .display-card { grid-column: span 12 !important; }
}
</style>
