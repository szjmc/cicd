<template>
  <div class="cb-page">
    <PageHeader title="数据中心总览"
      description="统一数据源管理 → 国内/国外双数据池 → 多渠道接入 → 原始数据 → 标准化 → 统一数据资产 → 业务模块调用。数据池、地区、国家、平台、采集方式各自独立建模，任何一环不合并成一个字段。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/datahub/overview</el-tag>
        <el-tag size="small" type="success">演示数据 is_test_data=true</el-tag>
      </template>
      <template #actions>
        <el-button size="small" @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <div class="kpis">
      <div class="kpi"><div class="n">{{ d.datasets ?? 0 }}</div><div class="l">数据集</div>
        <div class="s">私有 {{ d.datasets_private ?? 0 }} 个（默认不跨租户）</div></div>
      <div class="kpi"><div class="n">{{ d.unified_products ?? 0 }}</div><div class="l">统一商品资产</div>
        <div class="s">身份 {{ d.identities ?? 0 }} 个 · 已确认同款 {{ d.mapping_confirmed ?? 0 }}</div></div>
      <div class="kpi"><div class="n">{{ d.import_committed ?? 0 }}/{{ d.import_tasks ?? 0 }}</div>
        <div class="l">导入批次已入库</div><div class="s">原始资产 {{ d.raw_assets ?? 0 }} 份</div></div>
      <div class="kpi warn"><div class="n">{{ d.exceptions ?? 0 }}</div><div class="l">异常区待处理</div>
        <div class="s">标准化记录 {{ d.std_records ?? 0 }} 条</div></div>
      <div class="kpi"><div class="n">{{ d.connectors_authorized ?? 0 }}/{{ d.connectors ?? 0 }}</div>
        <div class="l">连接器已授权</div><div class="s">未授权/未开放 {{ d.connectors_blocked ?? 0 }} 个</div></div>
    </div>

    <div class="grid">
      <section class="cb-card">
        <div class="cb-card-head">
          <h3 class="cb-card-title">双数据池</h3>
          <span class="hint">池 / 地区 / 国家 / 平台 / 来源分开存储</span>
        </div>
        <div class="cb-card-body">
          <div class="pools">
            <div v-for="p in d.pools || []" :key="p.id" class="pool" :class="p.pool_type.toLowerCase()">
              <div class="pt">{{ p.name }}</div>
              <div class="pv">
                <span>{{ p.sources }} 个数据源</span>
                <span>{{ p.datasets }} 个数据集</span>
                <span>{{ p.records }} 条商品记录</span>
              </div>
              <el-button size="small" text @click="go(p.pool_type)">
                {{ p.pool_type === 'OUTSIDE' ? '进入国外数据池 →' : '进入国内数据池 →' }}
              </el-button>
            </div>
          </div>
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head">
          <h3 class="cb-card-title">最新数据质量</h3>
          <span class="hint">{{ d.quality?.checked_at ? fmt(d.quality.checked_at) : '暂无报告' }}</span>
        </div>
        <div class="cb-card-body">
          <div v-if="d.quality" class="q">
            <div class="qscore" :class="String(d.quality.status).toLowerCase()">
              {{ (Number(d.quality.score) * 100).toFixed(1) }}<small>分</small>
            </div>
            <div class="qmeta">
              <el-tag size="small" :type="d.quality.status === 'PASS' ? 'success' : d.quality.status === 'WARN' ? 'warning' : 'danger'">
                {{ d.quality.status }}
              </el-tag>
              <div class="dims">
                <span v-for="(v, k) in d.quality.dimensions || {}" :key="k">
                  {{ dimLabel(String(k)) }} {{ (Number(v) * 100).toFixed(0) }}%
                </span>
              </div>
            </div>
          </div>
          <div v-else class="cb-empty">还没有质量报告，导入一批数据后自动生成</div>
        </div>
      </section>
    </div>

    <div class="grid">
      <section class="cb-card cb-span">
        <div class="cb-card-head"><h3 class="cb-card-title">最近导入批次</h3>
          <el-button size="small" text @click="goPath('/data-hub/import')">文件导入 →</el-button></div>
        <div class="cb-card-body tight">
          <el-table :data="d.recent_import_tasks || []" size="small" border>
            <el-table-column prop="batch_no" label="批次" width="170" show-overflow-tooltip />
            <el-table-column prop="file" label="文件" min-width="120" show-overflow-tooltip />
            <el-table-column label="状态" width="100">
              <template #default="{ row }"><StatusTag :status="row.status" /></template>
            </el-table-column>
            <el-table-column label="行数（成功/失败）" width="130">
              <template #default="{ row }">{{ row.success }} / {{ row.failed }}（共 {{ row.rows }}）</template>
            </el-table-column>
            <el-table-column label="时间" width="140">
              <template #default="{ row }">{{ fmt(row.created_at) }}</template>
            </el-table-column>
          </el-table>
        </div>
      </section>

      <section class="cb-card cb-span">
        <div class="cb-card-head"><h3 class="cb-card-title">最近同步任务</h3>
          <el-button size="small" text @click="goPath('/data-hub/connectors')">API 连接器 →</el-button></div>
        <div class="cb-card-body tight">
          <el-table :data="d.recent_sync_tasks || []" size="small" border>
            <el-table-column prop="id" label="#" width="60" />
            <el-table-column label="状态" width="110">
              <template #default="{ row }">
                <el-tag size="small" :type="row.status === 'SUCCESS' ? 'success' : row.status === 'BLOCKED' ? 'danger' : 'warning'">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="说明" min-width="220">
              <template #default="{ row }">{{ row.blocked_reason || `拉取 ${row.pulled} 条` }}</template>
            </el-table-column>
            <el-table-column label="时间" width="140">
              <template #default="{ row }">{{ fmt(row.created_at) }}</template>
            </el-table-column>
          </el-table>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import { datahubApi } from '@/api'

const d = ref<any>({})
const router = useRouter()

const fmt = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 16) : '—')
const dimLabel = (k: string) => (({
  completeness: '完整性', accuracy: '准确性', consistency: '一致性',
  uniqueness: '唯一性', timeliness: '时效性', credibility: '可信度'
} as any)[k] || k)
const go = (type: string) => router.push(type === 'OUTSIDE' ? '/data-hub/pool-outside' : '/data-hub/pool-domestic')
const goPath = (p: string) => router.push(p)

async function load () {
  d.value = await datahubApi.overview()
}
onMounted(load)
</script>

<style scoped>
.kpis { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 12px; margin-bottom: 14px; }
.grid > * { min-width: 0; }
.kpi { background: #fff; border: 1px solid #e6e8eb; border-radius: 8px; padding: 12px 14px; }
.kpi .n { font-size: 22px; font-weight: 600; color: #1f2d3d; }
.kpi .l { font-size: 12px; color: #5a6474; margin-top: 2px; }
.kpi .s { font-size: 11px; color: #94a1b2; margin-top: 4px; }
.kpi.warn .n { color: #d97706; }
.grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 14px; margin-bottom: 14px; }
.pools { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px; }
.pool { border: 1px solid #e6e8eb; border-radius: 8px; padding: 12px; background: #fbfcfd; }
.pool.outside { border-left: 3px solid #2563eb; }
.pool.domestic { border-left: 3px solid #059669; }
.pt { font-weight: 600; font-size: 13px; margin-bottom: 6px; }
.pv { display: flex; gap: 10px; font-size: 12px; color: #64748b; flex-wrap: wrap; margin-bottom: 6px; }
.q { display: flex; gap: 16px; align-items: center; }
.qscore { font-size: 34px; font-weight: 700; color: #059669; }
.qscore.warn { color: #d97706; }
.qscore.fail { color: #dc2626; }
.qscore small { font-size: 12px; margin-left: 2px; color: #94a3b8; }
.dims { display: flex; gap: 10px; flex-wrap: wrap; font-size: 12px; color: #64748b; margin-top: 8px; }
.hint { font-size: 12px; color: #94a3b8; }
</style>
