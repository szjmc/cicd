<template>
  <div class="cb-page">
    <PageHeader title="仓库管理"
      description="补货落仓与调拨建议的基础主数据：容量、区域与默认仓。默认仓决定新建补货计划的默认收货仓，容量参与「仓位约束」收敛。">
      <template #actions>
        <el-button @click="reload">刷新</el-button>
        <el-button type="primary" @click="createOpen = true">新增仓库</el-button>
      </template>
    </PageHeader>

    <div class="cb-grid cols-4">
      <StatTile label="仓库数" :value="String(rows.length)" />
      <StatTile label="总容量" :value="totalCapacity.toLocaleString()" hint="capacity_units 之和" />
      <StatTile label="默认仓" :value="defaultName" tone="success" hint="新建补货计划的默认收货仓" />
      <StatTile label="库存分布" :value="String(inventory.length)" sub="SKU×仓 库存记录" />
    </div>

    <DataTable title="仓库列表" :rows="rows" :pager="false" :loading="loading"
      empty-text="还没有仓库" empty-hint="至少创建一个默认仓，补货与库存才有落点">
      <el-table :data="rows" size="small">
        <el-table-column prop="warehouse_code" label="编码" width="150">
          <template #default="{ row }"><span class="cb-mono">{{ row.warehouse_code }}</span></template>
        </el-table-column>
        <el-table-column prop="name" label="名称" min-width="180" />
        <el-table-column prop="region" label="区域" width="150" />
        <el-table-column label="容量" width="120" align="right">
          <template #default="{ row }">{{ (row.capacity_units ?? 0).toLocaleString() }}</template>
        </el-table-column>
        <el-table-column label="在库 SKU" width="110" align="right">
          <template #default="{ row }">{{ skuCount(row.id) }}</template>
        </el-table-column>
        <el-table-column label="默认仓" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.is_default ? 'success' : 'info'">{{ row.is_default ? '默认' : '—' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="96">
          <template #default="{ row }">
            <el-tag size="small" :type="row.is_active ? 'success' : 'info'">{{ row.is_active ? '启用' : '停用' }}</el-tag>
          </template>
        </el-table-column>
      </el-table>
    </DataTable>

    <section class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head">
        <h3 class="cb-card-title">在库分布（前 12 条）</h3>
        <span class="cb-muted">库存事实来自数据库，不由前端计算</span>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="inventory.slice(0, 12)" size="small">
          <el-table-column prop="sku_code" label="SKU" width="120">
            <template #default="{ row }"><span class="cb-mono">{{ row.sku_code }}</span></template>
          </el-table-column>
          <el-table-column prop="store_name" label="店铺" width="170" show-overflow-tooltip />
          <el-table-column prop="on_hand" label="在库" width="90" align="right" />
          <el-table-column prop="in_transit" label="在途" width="90" align="right" />
          <el-table-column prop="committed" label="占用" width="90" align="right" />
          <el-table-column label="可用 IP" width="110" align="right">
            <template #default="{ row }">
              {{ (row.on_hand ?? 0) + (row.in_transit ?? 0) - (row.committed ?? 0) }}
            </template>
          </el-table-column>
          <el-table-column prop="updated_at" label="更新时间" min-width="170">
            <template #default="{ row }">{{ fmt(row.updated_at) }}</template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <el-dialog v-model="createOpen" title="新增仓库" width="520px">
      <el-form label-width="96px">
        <el-form-item label="编码"><el-input v-model="form.warehouse_code" placeholder="WH-US-01" /></el-form-item>
        <el-form-item label="名称"><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="区域"><el-input v-model="form.region" placeholder="US-CA" /></el-form-item>
        <el-form-item label="容量"><el-input-number v-model="form.capacity_units" :min="0" :step="1000" /></el-form-item>
        <el-form-item label="设为默认"><el-switch v-model="form.is_default" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="create">保存</el-button>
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
import { commerceApi, supplyApi } from '@/api'

const rows = ref<any[]>([])
const inventory = ref<any[]>([])
const loading = ref(false)
const saving = ref(false)
const createOpen = ref(false)
const form = reactive<any>({ warehouse_code: '', name: '', region: '', capacity_units: 50000, is_default: false })

const totalCapacity = computed(() => rows.value.reduce((a, r) => a + (r.capacity_units || 0), 0))
const defaultName = computed(() => (rows.value.find((r) => r.is_default) || {}).name || '未设置')

function skuCount(warehouseId: number) {
  return inventory.value.filter((i) => i.warehouse_id === warehouseId).length
}
function fmt(v?: string) { return v ? v.replace('T', ' ').slice(0, 19) : '—' }

async function reload() {
  loading.value = true
  try {
    const [w, inv] = await Promise.all([
      supplyApi.warehouses(),
      commerceApi.inventory()
    ])
    rows.value = w || []
    inventory.value = (inv as any) || []
  } finally { loading.value = false }
}

async function create() {
  if (!form.warehouse_code || !form.name) { ElMessage.warning('编码与名称必填'); return }
  saving.value = true
  try {
    await supplyApi.createWarehouse({ ...form })
    ElMessage.success('仓库已创建')
    createOpen.value = false
    form.warehouse_code = ''
    form.name = ''
    await reload()
  } finally { saving.value = false }
}

onMounted(reload)
</script>
