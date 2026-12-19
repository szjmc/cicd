<template>
  <div class="cb-page">
    <PageHeader title="商品与 SKU" description="商品主数据与 SKU 维护。演示数据标记为 MOCK；删除为软删除（is_active=false）。">
      <template #actions>
        <el-input v-model="keyword" placeholder="搜索商品名" size="small" style="width: 180px" clearable @keyup.enter="load" />
        <el-button size="small" @click="load">查询</el-button>
        <el-button v-permission="buttonPermissionCode('/commerce/products', 'manage-products')" type="primary" size="small" @click="openCreate">新增商品</el-button>
      </template>
    </PageHeader>

    <section class="cb-card">
      <div class="cb-card-body tight">
        <el-table :data="products.items" size="small" highlight-current-row @row-click="selectProduct">
          <el-table-column prop="id" label="#" width="56" />
          <el-table-column prop="name" label="商品名称" min-width="200" />
          <el-table-column prop="brand" label="品牌" width="110" />
          <el-table-column prop="category" label="类目" width="110" />
          <el-table-column label="数据来源" width="110">
            <template #default="{ row }">
              <el-tag size="small" :type="row.data_source === 'MOCK' ? 'warning' : 'success'">{{ row.data_source }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="sku_count" label="SKU" width="70" align="center" />
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="row.is_active ? 'success' : 'info'">{{ row.is_active ? '在售' : '停用' }}</el-tag>
            </template>
          </el-table-column>
        </el-table>
        <div class="pager">
          <el-pagination background layout="total, prev, pager, next" :total="products.total"
                         :page-size="pageSize" :current-page="page" @current-change="onPage" />
        </div>
      </div>
    </section>

    <section v-if="current" class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head">
        <h3 class="cb-card-title">{{ current.name }} · SKU 列表</h3>
        <el-button v-permission="buttonPermissionCode('/commerce/products', 'manage-product-skus')" size="small" @click="skuVisible = true">新增 SKU</el-button>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="skus" size="small">
          <el-table-column prop="sku_code" label="SKU 编码" width="150" />
          <el-table-column prop="title" label="规格" min-width="160" />
          <el-table-column prop="cost_price" label="成本" width="100" align="right" />
          <el-table-column prop="sale_price" label="售价" width="100" align="right" />
          <el-table-column prop="currency" label="币种" width="80" />
        </el-table>
      </div>
    </section>

    <el-dialog v-model="createVisible" title="新增商品" width="480px">
      <el-form label-position="top">
        <el-form-item label="名称"><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="品牌"><el-input v-model="form.brand" /></el-form-item>
        <el-form-item label="类目"><el-input v-model="form.category" /></el-form-item>
        <el-form-item label="描述"><el-input v-model="form.description" type="textarea" :rows="2" /></el-form-item>
        <el-form-item label="数据来源">
          <el-select v-model="form.data_source" style="width: 100%">
            <el-option v-for="t in ['INTERNAL', 'MOCK', 'PAID_EXTERNAL', 'OPEN_PUBLIC']" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/commerce/products', 'manage-products')" type="primary" @click="create">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="skuVisible" title="新增 SKU" width="460px">
      <el-form label-position="top">
        <el-form-item label="SKU 编码"><el-input v-model="skuForm.sku_code" /></el-form-item>
        <el-form-item label="规格名称"><el-input v-model="skuForm.title" /></el-form-item>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 0 12px">
          <el-form-item label="成本"><el-input-number v-model="skuForm.cost_price" :min="0" style="width:100%" /></el-form-item>
          <el-form-item label="售价"><el-input-number v-model="skuForm.sale_price" :min="0" style="width:100%" /></el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="skuVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/commerce/products', 'manage-product-skus')" type="primary" @click="createSku">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { commerceApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const products = ref<any>({ items: [], total: 0 })
const page = ref(1)
const pageSize = 20
const keyword = ref('')
const current = ref<any>(null)
const skus = ref<any[]>([])
const createVisible = ref(false)
const skuVisible = ref(false)
const form = reactive({ name: '', brand: '', category: '', description: '', data_source: 'INTERNAL' })
const skuForm = reactive({ sku_code: '', title: '', cost_price: 0, sale_price: 0, currency: 'CNY' })

async function load() {
  products.value = await commerceApi.products({ page: page.value, page_size: pageSize, keyword: keyword.value || undefined })
}
function onPage(p: number) {
  page.value = p
  load()
}
async function selectProduct(row: any) {
  current.value = row
  skus.value = await commerceApi.skus(row.id)
}
async function create() {
  if (!form.name) return ElMessage.warning('请填写名称')
  await commerceApi.createProduct({ ...form })
  ElMessage.success('已创建')
  createVisible.value = false
  await load()
}
async function createSku() {
  if (!current.value) return
  if (!skuForm.sku_code) return ElMessage.warning('请填写 SKU 编码')
  await commerceApi.createSku({ ...skuForm, product_id: current.value.id })
  ElMessage.success('SKU 已创建')
  skuVisible.value = false
  skus.value = await commerceApi.skus(current.value.id)
}
function openCreate() {
  Object.assign(form, { name: '', brand: '', category: '', description: '', data_source: 'INTERNAL' })
  createVisible.value = true
}
onMounted(load)
</script>

<style scoped>
.pager { display: flex; justify-content: flex-end; padding: 10px 14px; }
</style>
