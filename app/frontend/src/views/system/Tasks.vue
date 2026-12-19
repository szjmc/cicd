<template>
  <div class="cb-page">
    <PageHeader title="任务中心" description="耗时操作（预测、内容生成、向量入库）在后台线程池执行，HTTP 请求不阻塞。支持进度、日志、重试、取消。">
      <template #actions>
        <el-select v-model="status" size="small" clearable placeholder="全部状态" style="width: 140px" @change="load">
          <el-option v-for="s in ['PENDING', 'RUNNING', 'SUCCESS', 'FAILED', 'CANCELLED']" :key="s" :label="s" :value="s" />
        </el-select>
        <el-button size="small" @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <section class="cb-card">
      <div class="cb-card-body tight">
        <el-table :data="rows.items" size="small" @row-click="openDetail">
          <el-table-column prop="id" label="#" width="56" />
          <el-table-column prop="task_type" label="类型" width="170" />
          <el-table-column prop="name" label="名称" min-width="160" show-overflow-tooltip />
          <el-table-column label="进度" width="140">
            <template #default="{ row }">
              <el-progress :percentage="row.progress" :stroke-width="6" :status="row.status === 'FAILED' ? 'exception' : (row.status === 'SUCCESS' ? 'success' : undefined)" />
            </template>
          </el-table-column>
          <el-table-column label="状态" width="110">
            <template #default="{ row }"><StatusTag :status="row.status" /></template>
          </el-table-column>
          <el-table-column prop="retry_count" label="重试" width="70" align="center" />
          <el-table-column label="操作" width="150" align="right">
            <template #default="{ row }">
              <el-button size="small" text :disabled="!['FAILED','CANCELLED'].includes(row.status)" @click.stop="retry(row)">重试</el-button>
              <el-button size="small" text type="danger" :disabled="['SUCCESS','FAILED','CANCELLED'].includes(row.status)" @click.stop="cancel(row)">取消</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div class="pager">
          <el-pagination background layout="total, prev, pager, next" :total="rows.total" :page-size="20"
                         :current-page="page" @current-change="onPage" />
        </div>
      </div>
    </section>

    <el-drawer v-model="drawer" title="任务详情" size="520px">
      <template v-if="detail">
        <dl class="cb-kv">
          <dt>任务 ID</dt><dd>#{{ detail.id }}</dd>
          <dt>类型</dt><dd>{{ detail.task_type }}</dd>
          <dt>状态</dt><dd><StatusTag :status="detail.status" /></dd>
          <dt>进度</dt><dd>{{ detail.progress }}%</dd>
          <dt>错误</dt><dd>{{ detail.error_message || '—' }}</dd>
        </dl>
        <h4 style="margin: 16px 0 8px; font-size: 13px">结果</h4>
        <pre class="cb-pre">{{ JSON.stringify(detail.result, null, 2) }}</pre>
        <h4 style="margin: 16px 0 8px; font-size: 13px">执行日志</h4>
        <div class="logs">
          <div v-for="l in detail.logs" :key="l.id" class="log-line">
            <span class="log-time">{{ new Date(l.created_at).toLocaleTimeString() }}</span>
            <span class="log-level" :class="l.level">{{ l.level }}</span>
            <span class="log-msg">{{ l.message }}</span>
          </div>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import { taskApi } from '@/api'

const rows = ref<any>({ items: [], total: 0 })
const page = ref(1)
const status = ref<string | undefined>()
const drawer = ref(false)
const detail = ref<any>(null)

async function load() {
  rows.value = await taskApi.list({ page: page.value, page_size: 20, status: status.value })
}
function onPage(p: number) { page.value = p; load() }
async function openDetail(row: any) {
  detail.value = await taskApi.detail(row.id)
  drawer.value = true
}
async function retry(row: any) {
  try {
    await taskApi.retry(row.id)
    ElMessage.success('已提交重试')
    await load()
  } catch { /* interceptor */ }
}
async function cancel(row: any) {
  try {
    await taskApi.cancel(row.id)
    ElMessage.success('已取消')
    await load()
  } catch { /* interceptor */ }
}
onMounted(load)
</script>

<style scoped>
.pager { display: flex; justify-content: flex-end; padding: 10px 14px; }
.logs { border: 1px solid var(--cb-border); border-radius: 6px; padding: 8px; max-height: 300px; overflow: auto; background: #fafbfc; }
.log-line { display: flex; gap: 8px; font-size: 11.5px; padding: 2px 0; }
.log-time { color: var(--cb-text-muted); font-family: monospace; }
.log-level { font-weight: 600; width: 44px; }
.log-level.ERROR { color: var(--cb-danger); }
.log-level.INFO { color: var(--cb-success); }
.log-msg { flex: 1; word-break: break-word; }
</style>
