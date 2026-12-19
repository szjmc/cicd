<template>
  <div class="cb-page">
    <PageHeader title="SKU 管理"
      description="SKU 是预测、补货与内容生成的最小单元。成本/售价用于毛利与约束计算；停用为软删（is_active=false），历史事实不受影响。">
      <template #actions>
        <el-input v-model="keyword" placeholder="搜索 SKU / 规格 / 商品" size="small" style="width: 210px"
          clearable @keyup.enter="applyFilter" @clear="applyFilter" />
        <el-select v-model="productFilter" placeholder="全部商品" size="small" clearable filterable
          style="width: 190px" @change="applyFilter">
          <el-option v-for="p in products" :key="p.id" :label="p.name" :value="p.id" />
        </el-select>
        <el-button @click="reload">刷新</el-button>
        <el-button v-permission="buttonPermissionCode('/commerce/skus', 'manage-skus')" type="primary" @click="createOpen = true">新增 SKU</el-button>
      </template>
    </PageHeader>

    <div class="cb-grid cols-4">
      <StatTile label="SKU 总数" :value="String(rows.length)" hint="本组织全部 SKU（含停用）" />
      <StatTile label="在售" :value="String(activeCount)" tone="success" />
      <StatTile label="缺成本" :value="String(missingCost)" :tone="missingCost ? 'warning' : 'success'"
        hint="成本缺失时选品不允许输出利润率" />
      <StatTile label="平均毛利率" :value="avgMargin" hint="(售价−成本)/售价，按币种分列不做换算" />
    </div>

    <DataTable title="SKU 列表" :rows="filtered" :pager="false" :sub="`筛选后 ${filtered.length} / ${rows.length}`"
      :loading="loading" empty-text="没有匹配的 SKU" empty-hint="换关键词，或先新增商品后再建 SKU">
      <el-table :data="filtered" size="small" max-height="560">
        <el-table-column prop="sku_code" label="SKU 编码" width="140">
          <template #default="{ row }"><span class="cb-mono">{{ row.sku_code }}</span></template>
        </el-table-column>
        <el-table-column prop="title" label="规格" min-width="180" show-overflow-tooltip />
        <el-table-column prop="product_name" label="所属商品" min-width="180" show-overflow-tooltip />
        <el-table-column label="成本" width="110" align="right">
          <template #default="{ row }">
            <span :class="row.cost_price ? '' : 'cb-muted'">{{ money(row.cost_price) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="售价" width="110" align="right">
          <template #default="{ row }">{{ money(row.sale_price) }}</template>
        </el-table-column>
        <el-table-column label="毛利率" width="96" align="right">
          <template #default="{ row }">{{ margin(row) }}</template>
        </el-table-column>
        <el-table-column prop="currency" label="币种" width="80" />
        <el-table-column label="状态" width="92">
          <template #default="{ row }">
            <el-tag size="small" :type="row.is_active ? 'success' : 'info'">{{ row.is_active ? '在售' : '停用' }}</el-tag>
          </template>
        </el-table-column>
      </el-table>
    </DataTable>

    <el-dialog v-model="createOpen" title="新增 SKU" width="520px">
      <el-form label-width="96px">
        <el-form-item label="所属商品">
          <el-select v-model="form.product_id" filterable placeholder="选择商品" style="width: 100%">
            <el-option v-for="p in products" :key="p.id" :value="p.id" :label="p.name" />
          </el-select>
        </el-form-item>
        <el-form-item label="SKU 编码"><el-input v-model="form.sku_code" placeholder="SKU2001" /></el-form-item>
        <el-form-item label="规格"><el-input v-model="form.title" /></el-form-item>
        <el-form-item label="成本"><el-input-number v-model="form.cost_price" :min="0" :precision="2" /></el-form-item>
        <el-form-item label="售价"><el-input-number v-model="form.sale_price" :min="0" :precision="2" /></el-form-item>
        <el-form-item label="币种">
          <el-select v-model="form.currency" style="width: 100%">
            <el-option v-for="c in ['CNY', 'USD', 'EUR']" :key="c" :label="c" :value="c" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createOpen = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/commerce/skus', 'manage-skus')" type="primary" :loading="saving" @click="create">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import DataTable from '@/components/DataTable.vue'
import { commerceApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const rows = ref<any[]>([])
const products = ref<any[]>([])
const loading = ref(false)
const saving = ref(false)
const keyword = ref('')
const productFilter = ref<number | undefined>()
const createOpen = ref(false)
const form = reactive<any>({ product_id: undefined, sku_code: '', title: '', cost_price: 0, sale_price: 0, currency: 'CNY' })

const filtered = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return rows.value.filter((r) => {
    if (productFilter.value && r.product_id !== productFilter.value) return false
    if (!kw) return true
    return [r.sku_code, r.title, r.product_name].some((v) => String(v || '').toLowerCase().includes(kw))
  })
})
const activeCount = computed(() => rows.value.filter((r) => r.is_active).length)
const missingCost = computed(() => rows.value.filter((r) => !r.cost_price).length)
const avgMargin = computed(() => {
  const list = rows.value.filter((r) => r.cost_price && r.sale_price)
  if (!list.length) return '—'
  const m = list.reduce((a, r) => a + (r.sale_price - r.cost_price) / r.sale_price, 0) / list.length
  return (m * 100).toFixed(1) + '%'
})

function money(v: any) { return typeof v === 'number' ? v.toFixed(2) : '—' }
function margin(row: any) {
  if (!row.cost_price || !row.sale_price) return '—'
  return (((row.sale_price - row.cost_price) / row.sale_price) * 100).toFixed(1) + '%'
}
function applyFilter() { /* computed 自动响应，仅用于回车/清空 */ }

async function reload() {
  loading.value = true
  try {
    const [skus, prods] = await Promise.all([
      commerceApi.skus(),
      commerceApi.products({ page: 1, page_size: 100 })
    ])
    rows.value = (skus as any) || []
    products.value = ((prods as any)?.items || []) as any[]
  } finally { loading.value = false }
}

async function create() {
  if (!form.product_id || !form.sku_code) { ElMessage.warning('商品与 SKU 编码必填'); return }
  saving.value = true
  try {
    await commerceApi.createSku({ ...form })
    ElMessage.success('SKU 已创建')
    createOpen.value = false
    form.sku_code = ''
    form.title = ''
    await reload()
  } finally { saving.value = false }
}

onMounted(reload)
</script>
