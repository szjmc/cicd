<template>
  <div class="cb-page">
    <PageHeader title="供应商与产能"
      description="补货引擎的约束来源：交期 L、MOQ、整箱量、月产能、保质期与单件物流成本。这些字段直接参与补货数量收敛，改动会影响试算结果。">
      <template #actions>
        <el-input v-model="q" placeholder="搜索编码/名称" size="small" style="width: 190px" clearable
          @keyup.enter="reload" @clear="reload" />
        <el-select v-model="status" placeholder="全部状态" size="small" clearable style="width: 130px" @change="reload">
          <el-option value="ACTIVE" label="ACTIVE" />
          <el-option value="INACTIVE" label="INACTIVE" />
        </el-select>
        <el-button @click="reload">刷新</el-button>
        <el-button type="primary" @click="openCreate">新增供应商</el-button>
      </template>
    </PageHeader>

    <div class="cb-grid cols-4">
      <StatTile label="供应商" :value="String(total)" hint="含停用，按组织隔离" />
      <StatTile label="平均交期" :value="avgLead + ' 天'" hint="参与 ROP 计算" tone="default" />
      <StatTile label="产能风险" :value="String(capacityRisk)" hint="月产能低于 MOQ×12 的供应商数" :tone="capacityRisk ? 'warning' : 'success'" />
      <StatTile label="默认仓库" :value="defaultWarehouse" hint="补货默认落仓" />
    </div>

    <DataTable title="供应商列表" :rows="rows" :total="total" :page="page" :page-size="pageSize"
      :loading="loading" :sub="`共 ${total} 家`" empty-text="该组织还没有供应商"
      empty-hint="新增供应商后即可在补货试算中引用其交期与约束" @page="onPage" @size="onSize">
      <el-table :data="rows" size="small" highlight-current-row @row-click="openSkus">
        <el-table-column prop="supplier_code" label="编码" width="140">
          <template #default="{ row }"><span class="cb-mono">{{ row.supplier_code }}</span></template>
        </el-table-column>
        <el-table-column prop="name" label="名称" min-width="200" show-overflow-tooltip />
        <el-table-column prop="contact_name" label="联系人" width="110" />
        <el-table-column label="交期 L" width="86" align="right">
          <template #default="{ row }">{{ row.lead_time_days }} 天</template>
        </el-table-column>
        <el-table-column prop="moq" label="MOQ" width="80" align="right" />
        <el-table-column prop="case_pack_qty" label="整箱" width="76" align="right" />
        <el-table-column label="月产能" width="100" align="right">
          <template #default="{ row }">{{ row.monthly_capacity?.toLocaleString?.() ?? row.monthly_capacity }}</template>
        </el-table-column>
        <el-table-column label="保质期" width="90" align="right">
          <template #default="{ row }">{{ row.shelf_life_days ? row.shelf_life_days + ' 天' : '—' }}</template>
        </el-table-column>
        <el-table-column prop="currency" label="币种" width="76" />
        <el-table-column label="评分" width="80" align="right">
          <template #default="{ row }">{{ row.rating ?? '—' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="96">
          <template #default="{ row }"><StatusTag :status="row.status" /></template>
        </el-table-column>
      </el-table>
    </DataTable>

    <el-drawer v-model="skuDrawer" :title="`供货关系 · ${current?.name || ''}`" size="46%">
      <div class="drawer-head">
        <span class="cb-muted">交期/成本为空时回落到供应商级默认值</span>
        <el-button size="small" type="primary" @click="linkOpen = true">关联 SKU</el-button>
      </div>
      <el-table :data="supplierSkus" size="small" v-loading="skuLoading" max-height="520">
        <el-table-column prop="sku_code" label="SKU" width="130">
          <template #default="{ row }"><span class="cb-mono">{{ row.sku_code }}</span></template>
        </el-table-column>
        <el-table-column prop="unit_cost" label="供货单价" width="110" align="right" />
        <el-table-column prop="currency" label="币种" width="80" />
        <el-table-column prop="moq" label="MOQ" width="80" align="right" />
        <el-table-column prop="case_pack_qty" label="整箱" width="80" align="right" />
        <el-table-column prop="lead_time_days" label="交期" width="80" align="right" />
        <el-table-column label="主供" width="76">
          <template #default="{ row }">
            <el-tag size="small" :type="row.is_primary ? 'success' : 'info'">{{ row.is_primary ? '是' : '否' }}</el-tag>
          </template>
        </el-table-column>
      </el-table>
    </el-drawer>

    <el-dialog v-model="createOpen" title="新增供应商" width="560px">
      <el-form label-width="96px">
        <el-form-item label="编码"><el-input v-model="form.supplier_code" placeholder="SUP-SZ-005" /></el-form-item>
        <el-form-item label="名称"><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="联系人"><el-input v-model="form.contact_name" /></el-form-item>
        <el-form-item label="交期(天)"><el-input-number v-model="form.lead_time_days" :min="0" :max="365" /></el-form-item>
        <el-form-item label="MOQ"><el-input-number v-model="form.moq" :min="1" /></el-form-item>
        <el-form-item label="整箱量"><el-input-number v-model="form.case_pack_qty" :min="1" /></el-form-item>
        <el-form-item label="月产能"><el-input-number v-model="form.monthly_capacity" :min="0" :step="1000" /></el-form-item>
        <el-form-item label="币种">
          <el-select v-model="form.currency" style="width: 100%">
            <el-option v-for="c in ['CNY', 'USD', 'EUR']" :key="c" :label="c" :value="c" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="create">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="linkOpen" title="关联 SKU" width="480px">
      <el-form label-width="92px">
        <el-form-item label="SKU">
          <el-select v-model="linkForm.sku_id" filterable placeholder="选择 SKU" style="width: 100%">
            <el-option v-for="s in allSkus" :key="s.id" :value="s.id" :label="`${s.sku_code} · ${s.product_name || ''}`" />
          </el-select>
        </el-form-item>
        <el-form-item label="供货单价"><el-input-number v-model="linkForm.unit_cost" :min="0" :precision="2" /></el-form-item>
        <el-form-item label="交期(天)"><el-input-number v-model="linkForm.lead_time_days" :min="0" :max="365" /></el-form-item>
        <el-form-item label="主供"><el-switch v-model="linkForm.is_primary" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="linkOpen = false">取消</el-button>
        <el-button type="primary" @click="link">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import StatusTag from '@/components/StatusTag.vue'
import DataTable from '@/components/DataTable.vue'
import { commerceApi, supplyApi } from '@/api'

const rows = ref<any[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)
const q = ref('')
const status = ref<string | undefined>()
const warehouses = ref<any[]>([])

const createOpen = ref(false)
const saving = ref(false)
const form = reactive<any>({
  supplier_code: '', name: '', contact_name: '', lead_time_days: 15,
  moq: 100, case_pack_qty: 20, monthly_capacity: 50000, currency: 'CNY'
})

const skuDrawer = ref(false)
const current = ref<any>(null)
const supplierSkus = ref<any[]>([])
const skuLoading = ref(false)
const linkOpen = ref(false)
const allSkus = ref<any[]>([])
const linkForm = reactive<any>({ sku_id: undefined, unit_cost: 0, lead_time_days: 15, is_primary: false })

const avgLead = computed(() => {
  const list = rows.value.filter((r) => typeof r.lead_time_days === 'number')
  if (!list.length) return '—'
  return (list.reduce((a, r) => a + r.lead_time_days, 0) / list.length).toFixed(1)
})
const capacityRisk = computed(() => rows.value.filter((r) => r.monthly_capacity && r.monthly_capacity < r.moq * 12).length)
const defaultWarehouse = computed(() => {
  const w = warehouses.value.find((x) => x.is_default) || warehouses.value[0]
  return w ? w.name : '—'
})

async function reload() {
  loading.value = true
  try {
    const res = await supplyApi.suppliers({
      page: page.value, page_size: pageSize.value,
      ...(status.value ? { status: status.value } : {}),
      ...(q.value ? { q: q.value } : {})
    })
    rows.value = res.items || []
    total.value = res.total || 0
  } finally { loading.value = false }
}

function onPage(p: number) { page.value = p; reload() }
function onSize(s: number) { pageSize.value = s; page.value = 1; reload() }

async function openSkus(row: any) {
  current.value = row
  skuDrawer.value = true
  skuLoading.value = true
  try {
    supplierSkus.value = await supplyApi.supplierSkus(row.id)
    if (!allSkus.value.length) allSkus.value = await commerceApi.skus()
  } finally { skuLoading.value = false }
}

function openCreate() { createOpen.value = true }

async function create() {
  if (!form.supplier_code || !form.name) { ElMessage.warning('编码与名称必填'); return }
  saving.value = true
  try {
    await supplyApi.createSupplier({ ...form })
    ElMessage.success('供应商已创建')
    createOpen.value = false
    form.supplier_code = ''
    form.name = ''
    await reload()
  } finally { saving.value = false }
}

async function link() {
  if (!linkForm.sku_id) { ElMessage.warning('请选择 SKU'); return }
  await supplyApi.linkSku(current.value.id, { ...linkForm })
  ElMessage.success('供货关系已建立')
  linkOpen.value = false
  supplierSkus.value = await supplyApi.supplierSkus(current.value.id)
}

onMounted(async () => {
  warehouses.value = await supplyApi.warehouses()
  await reload()
})
</script>

<style scoped>
.drawer-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
</style>
