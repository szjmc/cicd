<template>
  <div class="cb-page">
    <PageHeader title="库存" description="在库 / 在途 / 已承诺 / 安全库存。可用库存 = 在库 − 已承诺，低于安全库存的行会高亮。">
      <template #actions>
        <el-switch v-model="onlyLow" active-text="仅看预警" />
        <el-button size="small" @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <div class="cb-grid cols-4" style="margin-bottom: 12px">
      <StatTile label="库存行数" :value="rows.length" />
      <StatTile label="在库总量" :value="sum('on_hand')" />
      <StatTile label="在途总量" :value="sum('in_transit')" />
      <StatTile label="低于安全库存" :value="lowCount" :tone="lowCount ? 'warning' : 'success'" />
    </div>

    <section class="cb-card">
      <div class="cb-card-body tight">
        <el-table :data="filtered" size="small" max-height="560" :row-class-name="rowClass">
          <el-table-column prop="sku_code" label="SKU" width="120" />
          <el-table-column prop="store_name" label="店铺" min-width="150" />
          <el-table-column prop="on_hand" label="在库" width="90" align="right" />
          <el-table-column prop="in_transit" label="在途" width="90" align="right" />
          <el-table-column prop="committed" label="已承诺" width="90" align="right" />
          <el-table-column prop="available" label="可用" width="90" align="right" />
          <el-table-column prop="safety_stock" label="安全库存" width="100" align="right" />
          <el-table-column label="状态" width="110">
            <template #default="{ row }">
              <el-tag size="small" :type="row.below_safety ? 'danger' : 'success'">{{ row.below_safety ? '预警' : '正常' }}</el-tag>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import { commerceApi } from '@/api'

const rows = ref<any[]>([])
const onlyLow = ref(false)

const lowCount = computed(() => rows.value.filter((r) => r.below_safety).length)
const filtered = computed(() => (onlyLow.value ? rows.value.filter((r) => r.below_safety) : rows.value))
const sum = (k: string) => rows.value.reduce((acc, r) => acc + (r[k] || 0), 0)
const rowClass = ({ row }: any) => (row.below_safety ? 'low-row' : '')

async function load() {
  rows.value = await commerceApi.inventory()
}
onMounted(load)
</script>

<style scoped>
:deep(.low-row) { background: #fdf6f6; }
</style>
