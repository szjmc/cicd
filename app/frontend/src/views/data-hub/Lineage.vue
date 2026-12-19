<template>
  <div class="cb-page">
    <PageHeader title="数据血缘"
      description="13 项可追溯：数据集与版本、来源、池 / 地区 / 国家 / 平台、接入方式、批次、映射版本、清洗规则、质量报告、采集时间，外加完整链路与「被谁用过」。业务侧每调用一次统一数据服务，就会在这里留下痕迹。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/datahub/lineage</el-tag>
        <el-tag size="small" type="success">可反向追到原始文件 / API 响应 / 页面快照</el-tag>
      </template>
      <template #actions><el-button size="small" @click="load">刷新</el-button></template>
    </PageHeader>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">血缘记录（{{ total }} 条）</h3>
        <div class="filters">
          <el-select v-model="entityType" size="small" clearable placeholder="实体类型" style="width: 160px" @change="load">
            <el-option label="标准化记录" value="STD_RECORD" />
            <el-option label="原始资产" value="RAW_ASSET" />
            <el-option label="统一商品" value="UNIFIED_PRODUCT" />
          </el-select>
        </div>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="rows" size="small" border @row-click="open">
          <el-table-column prop="id" label="#" width="70" />
          <el-table-column prop="entity_type" label="实体" width="150" />
          <el-table-column prop="entity_id" label="实体ID" width="90" />
          <el-table-column label="数据集" min-width="160">
            <template #default="{ row }">{{ row.dataset?.code || '—' }}<span v-if="row.dataset_version"> v{{ row.dataset_version }}</span></template>
          </el-table-column>
          <el-table-column label="池/国家/平台" width="200">
            <template #default="{ row }">{{ row.pool_code || '—' }} / {{ row.country_code || '—' }} / {{ row.platform_code || '—' }}</template>
          </el-table-column>
          <el-table-column label="接入方式" width="140">
            <template #default="{ row }"><el-tag size="small" type="info">{{ row.access_method_label }}</el-tag></template>
          </el-table-column>
          <el-table-column label="采集时间" width="140"><template #default="{ row }">{{ fmt(row.collected_at) }}</template></el-table-column>
          <el-table-column label="被调用" width="80">
            <template #default="{ row }">{{ row.consumed_by?.length || 0 }} 次</template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <el-drawer v-model="drawer" :title="`血缘 #${cur?.id || ''}`" size="560px">
      <template v-if="cur">
        <div class="chain">
          <div v-for="(s, i) in cur.chain" :key="i" class="step">
            <span class="dot" /><span class="nm">{{ s.step }}</span>
            <span class="mono">{{ JSON.stringify(s) }}</span>
          </div>
        </div>
        <h4 class="h4">13 项追溯字段</h4>
        <div class="fields">
          <div v-for="f in cur.fields" :key="f" class="kv">
            <span>{{ f }}</span><b>{{ valOf(f) }}</b>
          </div>
        </div>
        <h4 class="h4">业务调用记录（consumed_by）</h4>
        <el-table :data="cur.consumed_by" size="small" border>
          <el-table-column prop="module" label="模块" width="180" />
          <el-table-column prop="action" label="动作" width="150" />
          <el-table-column prop="user_id" label="用户" width="80" />
          <el-table-column label="时间" min-width="150"><template #default="{ row }">{{ fmt(row.at) }}</template></el-table-column>
        </el-table>
        <div v-if="!cur.consumed_by?.length" class="cb-empty">还没有业务模块调用过这条数据</div>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import { datahubApi } from '@/api'

const rows = ref<any[]>([])
const total = ref(0)
const entityType = ref('')
const cur = ref<any>(null)
const drawer = ref(false)
const fmt = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 19) : '—')

async function load () {
  const d = await datahubApi.lineageList({ page_size: 50, entity_type: entityType.value || undefined })
  rows.value = d.items || []
  total.value = d.total || 0
}
async function open (row: any) {
  cur.value = await datahubApi.lineage(row.id)
  drawer.value = true
}
function valOf (f: string) {
  const v = cur.value?.[f]
  if (v === null || v === undefined || v === '') return '—'
  return typeof v === 'object' ? JSON.stringify(v) : String(v)
}
onMounted(load)
</script>

<style scoped>
.filters { display: flex; gap: 8px; }
.chain { display: flex; flex-direction: column; gap: 8px; margin-bottom: 10px; }
.step { display: flex; gap: 8px; align-items: center; font-size: 12px; }
.dot { width: 8px; height: 8px; border-radius: 50%; background: #2563eb; flex: none; }
.nm { font-weight: 600; color: #1f2d3d; width: 110px; }
.mono { font-family: ui-monospace, monospace; font-size: 11px; color: #64748b; word-break: break-all; }
.h4 { font-size: 13px; margin: 14px 0 6px; }
.kv { display: flex; gap: 10px; font-size: 12px; padding: 3px 0; border-bottom: 1px dashed #eef1f4; }
.kv span { width: 140px; color: #94a3b8; flex: none; font-family: ui-monospace, monospace; }
</style>
