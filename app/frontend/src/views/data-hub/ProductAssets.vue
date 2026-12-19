<template>
  <div class="cb-page">
    <PageHeader title="统一商品资产"
      description="标准化后的统一资产：一个商品可以来自 API、Excel、采集三路，每路都保留原始记录；只有平台 ID 或 GTIN 充分匹配才自动认定同款，品牌+型号只算疑似，标题/图片相似只作提示。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/datahub/products</el-tag>
        <el-tag size="small" type="success">已确认同款 / 疑似 / 规格不一致 / 套装不同均可筛</el-tag>
      </template>
      <template #actions>
        <el-button size="small" @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">商品资产（{{ total }} 条）</h3>
        <div class="filters">
          <el-select v-model="f.country" size="small" clearable placeholder="国家" style="width: 110px" @change="load">
            <el-option v-for="c in countries" :key="c.code" :label="c.name" :value="c.code" />
          </el-select>
          <el-select v-model="f.platform" size="small" clearable placeholder="平台" style="width: 140px" @change="load">
            <el-option v-for="p in platforms" :key="p.code" :label="p.name" :value="p.code" />
          </el-select>
          <el-select v-model="f.access_method" size="small" clearable placeholder="接入方式" style="width: 150px" @change="load">
            <el-option v-for="m in methods" :key="m.code" :label="m.label" :value="m.code" />
          </el-select>
          <el-input v-model="f.q" size="small" placeholder="标题关键词" style="width: 170px" clearable @change="load" />
        </div>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="rows" size="small" border @row-click="openDetail">
          <el-table-column prop="id" label="#" width="60" />
          <el-table-column prop="title" label="标题" min-width="240" />
          <el-table-column label="池 / 国家 / 平台" width="180">
            <template #default="{ row }">{{ poolCode(row.pool_id) }} / {{ row.country_code || '—' }} / {{ row.platform_code || '—' }}</template>
          </el-table-column>
          <el-table-column label="接入方式" width="130">
            <template #default="{ row }"><el-tag size="small" type="info">{{ row.access_method }}</el-tag></template>
          </el-table-column>
          <el-table-column label="原币价" width="110">
            <template #default="{ row }">{{ row.price === null ? '未知' : `${row.price} ${row.currency || ''}` }}</template>
          </el-table-column>
          <el-table-column label="折合 CNY" width="110">
            <template #default="{ row }">{{ row.price_cny === null ? '未知' : row.price_cny }}</template>
          </el-table-column>
          <el-table-column label="身份" width="120">
            <template #default="{ row }">{{ row.global_product_id ? `GP#${row.global_product_id}` : '待匹配' }}</template>
          </el-table-column>
          <el-table-column label="质量" width="90">
            <template #default="{ row }"><StatusTag :status="row.quality_status" /></template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <el-drawer v-model="drawer" :title="cur?.title || '商品详情'" size="620px">
      <template v-if="cur">
        <div class="kv"><span>统一编码</span><b>{{ cur.unified_code }}</b></div>
        <div class="kv"><span>来源</span><b>池 #{{ cur.pool_id }} · {{ cur.country_code || '—' }} · {{ cur.platform_code || '—' }} · {{ cur.access_method }}</b></div>
        <div class="kv"><span>价格</span><b>{{ cur.price === null ? '未知（未填 0）' : `${cur.price} ${cur.currency}` }} → {{ cur.price_cny === null ? '无法折算' : cur.price_cny }} CNY（汇率 {{ cur.fx_rate || '—' }}）</b></div>
        <div class="kv"><span>零值标记</span><b>{{ cur.is_zero_value?.price ? '真实零价' : '非零' }}</b></div>
        <div class="kv"><span>身份</span><b>{{ cur.identity ? `${cur.identity.global_product_id}（${cur.identity.identity_type} / ${cur.identity.status}）` : '尚未建立身份' }}</b></div>

        <h4 class="h4">来源映射（同款判定）</h4>
        <el-table :data="cur.mappings" size="small" border>
          <el-table-column prop="platform_code" label="平台" width="110" />
          <el-table-column prop="external_id" label="外部 ID" width="130" />
          <el-table-column prop="match_method" label="匹配方式" width="120" />
          <el-table-column label="结论" width="130">
            <template #default="{ row }">
              <el-tag size="small" :type="row.match_status === 'CONFIRMED' ? 'success' : row.match_status === 'SUSPECTED' ? 'warning' : 'info'">
                {{ row.status_label }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="置信度" width="80">
            <template #default="{ row }">{{ row.confidence }}</template>
          </el-table-column>
          <el-table-column label="操作" width="150">
            <template #default="{ row }">
              <el-button v-permission="buttonPermissionCode('/data-hub/products', 'confirm-identity')" size="small" text @click="act(row.id, 'CONFIRM')">确认同款</el-button>
              <el-button v-permission="buttonPermissionCode('/data-hub/products', 'confirm-identity')" size="small" text @click="act(row.id, 'DETACH')">解除</el-button>
            </template>
          </el-table-column>
        </el-table>

        <h4 class="h4">血缘（{{ cur.lineage?.field_count || 13 }} 项）</h4>
        <div class="lin">
          <div class="kv"><span>数据集</span><b>{{ cur.lineage?.dataset?.code || '—' }}（v{{ cur.lineage?.dataset_version || '—' }}）</b></div>
          <div class="kv"><span>来源/接入</span><b>source #{{ cur.lineage?.source_id || '—' }} · {{ cur.lineage?.access_method_label }}</b></div>
          <div class="kv"><span>池/地区/国家/平台</span><b>{{ cur.lineage?.pool_code }} / {{ cur.lineage?.region_code }} / {{ cur.lineage?.country_code }} / {{ cur.lineage?.platform_code }}</b></div>
          <div class="kv"><span>批次/映射/规则</span><b>#{{ cur.lineage?.import_task_id || '—' }} · {{ cur.lineage?.mapping_version }} · {{ cur.lineage?.cleaning_task }}</b></div>
          <div class="kv"><span>采集时间</span><b>{{ fmt(cur.lineage?.collected_at) }}</b></div>
          <div class="kv"><span>链路</span><b class="mono">{{ JSON.stringify(cur.lineage?.chain) }}</b></div>
          <div class="kv"><span>被谁用过</span><b class="mono">{{ JSON.stringify(cur.lineage?.consumed_by) }}</b></div>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import { datahubApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const rows = ref<any[]>([])
const total = ref(0)
const cur = ref<any>(null)
const drawer = ref(false)
const pools = ref<any[]>([])
const countries = ref<any[]>([])
const platforms = ref<any[]>([])
const methods = ref<any[]>([])
const f = reactive<Record<string, any>>({ country: '', platform: '', access_method: '', q: '' })

const fmt = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 19) : '—')
const poolCode = (id: number) => pools.value.find((p: any) => p.id === id)?.code || '—'

async function load () {
  const d = await datahubApi.products({ page_size: 50, ...f })
  rows.value = d.items || []
  total.value = d.total || 0
}
async function openDetail (row: any) {
  cur.value = await datahubApi.product(row.id)
  drawer.value = true
}
async function act (id: number, action: string) {
  try {
    await datahubApi.confirmMapping(id, action)
    ElMessage.success(action === 'CONFIRM' ? '已确认同款' : '已解除关联并新建身份')
    cur.value = await datahubApi.product(cur.value.id)
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '操作失败')
  }
}
onMounted(async () => {
  const c = await datahubApi.catalog()
  pools.value = c.pools || []
  countries.value = c.countries || []
  platforms.value = c.platforms || []
  methods.value = c.access_methods || []
  await load()
})
</script>

<style scoped>
.filters { display: flex; gap: 8px; flex-wrap: wrap; }
.kv { display: flex; gap: 10px; font-size: 12px; padding: 4px 0; border-bottom: 1px dashed #eef1f4; }
.kv span { width: 130px; color: #94a3b8; flex: none; }
.h4 { font-size: 13px; margin: 14px 0 6px; }
.mono { font-family: ui-monospace, monospace; font-size: 11px; color: #475569; word-break: break-all; }
</style>
