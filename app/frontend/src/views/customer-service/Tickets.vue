<template>
  <div class="cb-page">
    <PageHeader title="售后工单与统计" description="退款/赔偿等高风险动作必须完成订单核验并由第二人审批（审批人与提交人分离），系统会拒绝自审。">
      <template #actions>
        <el-button v-permission="buttonPermissionCode('/customer-service/tickets', 'create-ticket')" type="primary" @click="createVisible = true">新建工单</el-button>
      </template>
    </PageHeader>

    <div class="cb-grid cols-4" style="margin-bottom: 12px">
      <StatTile label="会话总数" :value="stats.conversations ?? '—'" />
      <StatTile label="消息总数" :value="stats.messages ?? '—'" />
      <StatTile label="AI 草稿数" :value="stats.ai_drafts ?? '—'" sub="均需人工确认" />
      <StatTile label="待审批工单" :value="stats.tickets_by_status?.PENDING_APPROVAL ?? 0" :tone="'warning'" />
    </div>

    <div class="cb-grid cols-2 tickets-grid">
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">售后工单</h3>
          <el-button size="small" @click="load">刷新</el-button></div>
        <div class="cb-card-body tight">
          <el-table :data="tickets" size="small">
            <el-table-column prop="id" label="#" width="48" />
            <el-table-column prop="title" label="标题" min-width="110" show-overflow-tooltip />
            <el-table-column prop="ticket_type" label="类型" width="96" />
            <el-table-column label="金额" width="92" align="right">
              <template #default="{ row }">{{ row.amount != null ? `${row.amount} ${row.currency}` : '—' }}</template>
            </el-table-column>
            <el-table-column label="订单核验" width="84" align="center">
              <template #default="{ row }">
                <el-tag size="small" :type="row.verified ? 'success' : 'danger'">{{ row.verified ? '已核验' : '未核验' }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="104">
              <template #default="{ row }"><StatusTag :status="row.status" /></template>
            </el-table-column>
            <el-table-column label="操作" width="118" align="right">
              <template #default="{ row }">
                <template v-if="row.status === 'PENDING_APPROVAL'">
                  <el-button v-permission="buttonPermissionCode('/customer-service/tickets', 'approve-ticket')" size="small" type="success" text :disabled="!auth.has('cs:ticket:approve')" @click="approve(row.id, 'APPROVED')">通过</el-button>
                  <el-button v-permission="buttonPermissionCode('/customer-service/tickets', 'approve-ticket')" size="small" type="danger" text :disabled="!auth.has('cs:ticket:approve')" @click="approve(row.id, 'REJECTED')">驳回</el-button>
                </template>
                <span v-else class="cb-muted">—</span>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">客服统计</h3></div>
        <div class="cb-card-body">
          <EChart v-if="ticketChart" :option="ticketChart" :height="240" />
          <div class="cb-hint" style="margin-top: 10px">
            外部消息通道未配置时，确认发送后状态记为 <span class="cb-mono">UNKNOWN</span>，系统不会伪造「发送成功」。
          </div>
        </div>
      </section>
    </div>

    <el-dialog v-model="createVisible" title="新建售后工单" width="520px">
      <el-form label-position="top">
        <el-form-item label="工单类型">
          <el-select v-model="form.ticket_type" style="width: 100%">
            <el-option label="退款 REFUND" value="REFUND" />
            <el-option label="赔偿 COMPENSATION" value="COMPENSATION" />
            <el-option label="补发 REPLACEMENT" value="REPLACEMENT" />
            <el-option label="其他 OTHER" value="OTHER" />
          </el-select>
        </el-form-item>
        <el-form-item label="标题"><el-input v-model="form.title" /></el-form-item>
        <el-form-item label="关联订单号（高风险类型必填并核验）"><el-input v-model="form.order_no" placeholder="MOCK-20261101-00001" /></el-form-item>
        <el-form-item label="金额"><el-input-number v-model="form.amount" :min="0" :precision="2" /></el-form-item>
        <el-form-item label="说明"><el-input v-model="form.description" type="textarea" :rows="3" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/customer-service/tickets', 'create-ticket')" type="primary" :loading="saving" @click="create">提交审批</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import StatusTag from '@/components/StatusTag.vue'
import EChart from '@/components/EChart.vue'
import { csApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { buttonPermissionCode } from '@/router/menu'

const auth = useAuthStore()
const tickets = ref<any[]>([])
const stats = ref<any>({})
const createVisible = ref(false)
const saving = ref(false)
const form = reactive({ ticket_type: 'REFUND', title: '', order_no: '', amount: 0, description: '' })

const ticketChart = computed(() => {
  const by = stats.value?.tickets_by_status || {}
  const entries = Object.entries(by)
  if (!entries.length) return null
  return {
    grid: { left: 70, right: 20, top: 16, bottom: 24 },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'value', splitLine: { lineStyle: { color: '#eef0f3' } }, axisLabel: { color: '#8b929e', fontSize: 10.5 } },
    yAxis: { type: 'category', data: entries.map(([k]) => k), axisLabel: { color: '#8b929e', fontSize: 10.5 } },
    series: [{ type: 'bar', data: entries.map(([, v]) => v), barWidth: 16, itemStyle: { color: '#3b5bdb', borderRadius: [0, 3, 3, 0] } }]
  }
})

async function load() {
  const [t, s] = await Promise.all([csApi.tickets(), csApi.stats()])
  tickets.value = t
  stats.value = s
}

async function approve(id: number, decision: string) {
  try {
    const { value } = await ElMessageBox.prompt(`确认${decision === 'APPROVED' ? '通过' : '驳回'}该工单？`, '审批确认', {
      inputPlaceholder: '审批意见（可选）', confirmButtonText: '确认', cancelButtonText: '取消'
    })
    await csApi.approveTicket(id, decision, value || '')
    ElMessage.success('审批已记录')
    await load()
  } catch (e: any) {
    if (e !== 'cancel') { /* interceptor shows error */ }
  }
}

async function create() {
  if (!form.title) return ElMessage.warning('请填写标题')
  saving.value = true
  try {
    await csApi.createTicket({ ...form, order_no: form.order_no || undefined })
    ElMessage.success('工单已创建，等待审批')
    createVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.tickets-grid { grid-template-columns: 1.45fr minmax(0, 1fr); }
@media (max-width: 1100px) { .tickets-grid { grid-template-columns: minmax(0, 1fr); } }
</style>
