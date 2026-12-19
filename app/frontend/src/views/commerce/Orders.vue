<template>
  <div class="cb-page">
    <PageHeader title="订单" description="订单与订单明细。订单金额与毛利数据是 BI 与预测的事实来源。">
      <template #actions>
        <el-select v-model="status" size="small" clearable placeholder="全部状态" style="width: 140px" @change="load">
          <el-option v-for="s in ['PENDING', 'PAID', 'SHIPPED', 'CANCELLED']" :key="s" :label="s" :value="s" />
        </el-select>
        <el-button size="small" @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <section class="cb-card">
      <div class="cb-card-body tight">
        <el-table :data="rows.items" size="small" @row-click="openDetail">
          <el-table-column prop="order_no" label="订单号" width="200" />
          <el-table-column label="金额" width="140" align="right">
            <template #default="{ row }">{{ Number(row.total_amount).toLocaleString() }} {{ row.currency }}</template>
          </el-table-column>
          <el-table-column prop="status" label="状态" width="110" />
          <el-table-column label="下单时间" width="180">
            <template #default="{ row }">{{ row.ordered_at ? new Date(row.ordered_at).toLocaleString() : '—' }}</template>
          </el-table-column>
          <el-table-column prop="platform_id" label="平台 ID" width="100" />
        </el-table>
        <div class="pager">
          <el-pagination background layout="total, prev, pager, next" :total="rows.total"
                         :page-size="20" :current-page="page" @current-change="onPage" />
        </div>
      </div>
    </section>

    <el-drawer v-model="drawer" title="订单详情" size="480px">
      <template v-if="detail">
        <dl class="cb-kv">
          <dt>订单号</dt><dd class="cb-mono">{{ detail.order_no }}</dd>
          <dt>状态</dt><dd>{{ detail.status }}</dd>
          <dt>金额</dt><dd>{{ detail.total_amount }} {{ detail.currency }}</dd>
          <dt>下单时间</dt><dd>{{ detail.ordered_at ? new Date(detail.ordered_at).toLocaleString() : '—' }}</dd>
        </dl>
        <h4 style="margin: 16px 0 8px; font-size: 13px">订单明细</h4>
        <el-table :data="detail.items" size="small">
          <el-table-column prop="sku_id" label="SKU ID" width="80" />
          <el-table-column prop="quantity" label="数量" width="70" />
          <el-table-column prop="unit_price" label="单价" width="90" align="right" />
          <el-table-column prop="cost_price" label="成本" width="90" align="right" />
        </el-table>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import { commerceApi } from '@/api'

const rows = ref<any>({ items: [], total: 0 })
const page = ref(1)
const status = ref<string | undefined>()
const drawer = ref(false)
const detail = ref<any>(null)

async function load() {
  rows.value = await commerceApi.orders({ page: page.value, page_size: 20, status: status.value })
}
function onPage(p: number) {
  page.value = p
  load()
}
async function openDetail(row: any) {
  detail.value = await commerceApi.orderDetail(row.id)
  drawer.value = true
}
onMounted(load)
</script>

<style scoped>
.pager { display: flex; justify-content: flex-end; padding: 10px 14px; }
</style>
