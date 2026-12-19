<template>
  <div class="cb-page">
    <PageHeader title="审计日志" description="关键业务操作（审批、发布、下单、审核、生成）均写入审计表，按组织隔离，仅授权人员可查看。">
      <template #actions>
        <el-input v-model="action" placeholder="按 action 过滤，如 REPLENISHMENT_APPROVED" size="small"
                  style="width: 280px" clearable @keyup.enter="load" />
        <el-button size="small" @click="load">查询</el-button>
      </template>
    </PageHeader>

    <section class="cb-card">
      <div class="cb-card-body tight">
        <el-table :data="rows.items" size="small">
          <el-table-column prop="id" label="#" width="70" />
          <el-table-column prop="created_at" label="时间" width="165">
            <template #default="{ row }">{{ new Date(row.created_at).toLocaleString() }}</template>
          </el-table-column>
          <el-table-column prop="action" label="动作" width="205" />
          <el-table-column prop="resource" label="资源" width="135" />
          <el-table-column prop="resource_id" label="资源 ID" width="80" />
          <el-table-column prop="user_id" label="操作人" width="75" />
          <el-table-column prop="detail" label="详情" min-width="205" show-overflow-tooltip />
          <el-table-column prop="ip_address" label="IP" width="120" />
        </el-table>
        <div class="pager">
          <el-pagination background layout="total, prev, pager, next" :total="rows.total" :page-size="20"
                         :current-page="page" @current-change="onPage" />
        </div>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import { systemApi } from '@/api'

const rows = ref<any>({ items: [], total: 0 })
const page = ref(1)
const action = ref('')

async function load() {
  rows.value = await systemApi.auditLogs({ page: page.value, page_size: 20, action: action.value || undefined })
}
function onPage(p: number) { page.value = p; load() }
onMounted(load)
</script>

<style scoped>
.pager { display: flex; justify-content: flex-end; padding: 10px 14px; }
</style>
