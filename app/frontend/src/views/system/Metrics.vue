<template>
  <div class="cb-page">
    <PageHeader
      title="指标管理"
      description="指标口径集中定义（表名 + 公式 + 单位），BI 问数与经营总览都按这里的口径取数，避免同一个指标出现两套算法。"
    >
      <template #actions>
        <el-button @click="load" :loading="loading"><el-icon><Refresh /></el-icon><span style="margin-left: 5px">刷新</span></el-button>
        <el-button type="primary" @click="$router.push('/system/metric-data')">
          <el-icon><PieChart /></el-icon><span style="margin-left: 5px">查看指标数据</span>
        </el-button>
      </template>
    </PageHeader>

    <div class="cb-grid cols-4 kpi-row">
      <StatTile icon="Odometer" label="指标总数" :value="metrics.length" sub="由 seed 初始化" />
      <StatTile icon="Money" label="收入类" :value="byGroup('revenue')" sub="销售额等" />
      <StatTile icon="Goods" label="数量类" :value="byGroup('volume')" sub="订单数 / 销量" />
      <StatTile icon="Box" label="库存与利润" :value="byGroup('inventory') + byGroup('profit')" sub="库存 / 毛利" />
    </div>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">指标定义</h3>
        <span class="cb-muted">口径（formula）为只读，改动需要改 seed / 迁移脚本，避免线上口径漂移</span>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="metrics" size="small" v-loading="loading">
          <el-table-column prop="metric_code" label="指标编码" width="180">
            <template #default="{ row }"><span class="cb-mono">{{ row.metric_code }}</span></template>
          </el-table-column>
          <el-table-column prop="metric_name" label="指标名称" width="150" />
          <el-table-column prop="formula" label="口径 / 公式" min-width="360" show-overflow-tooltip />
          <el-table-column prop="unit" label="单位" width="90" align="center" />
          <el-table-column label="状态" width="100" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="row.is_active ? 'success' : 'info'" effect="light">
                {{ row.is_active ? '启用' : '停用' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="130" align="right">
            <template #default="{ row }">
              <el-button size="small" text type="primary" @click="query(row)">查数值</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <section class="cb-card" style="margin-top: 16px">
      <div class="cb-card-head"><h3 class="cb-card-title">口径说明</h3></div>
      <div class="cb-card-body">
        <ul class="note-list">
          <li><strong>销售额</strong>按订单币种分别统计，<strong>禁止跨币种直接汇总</strong>（系统没有实时汇率源，不做隐式换算）。</li>
          <li><strong>库存不足 SKU</strong> 的判定是 <span class="cb-mono">on_hand - committed &lt; safety_stock</span>，与补货引擎的 IP（库存位置）口径一致。</li>
          <li><strong>毛利</strong>依赖 SKU 成本价；成本未知时不会用 0 代替，相关结论会标注为不可用。</li>
          <li>指标数值通过 BI 查询链路取数：只读 SQL + 组织隔离 + 表白名单校验，每次查询都会写入查询追踪。</li>
        </ul>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import { biApi } from '@/api'

const router = useRouter()
const loading = ref(false)
const metrics = ref<any[]>([])

function byGroup(g: string) {
  const map: Record<string, string[]> = {
    revenue: ['sales_amount'],
    volume: ['order_count', 'units_sold'],
    profit: ['gross_profit'],
    inventory: ['inventory_on_hand', 'low_stock_sku']
  }
  return metrics.value.filter((m) => (map[g] || []).includes(m.metric_code)).length
}

function query(row: any) {
  router.push({ path: '/system/metric-data', query: { code: row.metric_code } })
}

async function load() {
  loading.value = true
  try {
    metrics.value = (await biApi.metrics()) || []
  } finally {
    loading.value = false
  }
}
onMounted(load)
</script>

<style scoped>
.kpi-row { margin-bottom: 16px; }
.note-list { margin: 0; padding-left: 18px; font-size: 12.5px; line-height: 1.9; color: var(--cb-text-secondary); }
</style>
