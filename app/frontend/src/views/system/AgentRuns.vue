<template>
  <div class="cb-page">
    <PageHeader title="Agent 运行记录"
      description="每个 Agent 都跑在自己的 LangGraph 上：guard → plan → route → Skill 节点 → finalize，运行、消息与 Skill 执行全部落库可追溯。">
      <template #actions>
        <el-select v-model="filterAgent" placeholder="全部 Agent" clearable size="default" style="width: 180px" @change="reload">
          <el-option v-for="g in graphs" :key="g.agent_id" :label="g.agent_name" :value="g.agent_id" />
        </el-select>
        <el-button @click="reload">刷新</el-button>
      </template>
    </PageHeader>

    <div class="stat-row">
      <div class="cb-card stat"><div class="stat-label">运行总数</div><div class="stat-value">{{ total }}</div></div>
      <div class="cb-card stat"><div class="stat-label">成功</div><div class="stat-value ok">{{ successCount }}</div></div>
      <div class="cb-card stat"><div class="stat-label">失败</div><div class="stat-value bad">{{ failedCount }}</div></div>
      <div class="cb-card stat"><div class="stat-label">需人工确认</div><div class="stat-value">{{ confirmCount }}</div></div>
      <div class="cb-card stat"><div class="stat-label">图运行时</div><div class="stat-value small">langgraph · lg1</div></div>
    </div>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">运行列表</h3>
        <span class="cb-muted">{{ graphs.length }} 个 Agent 已接入</span>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="runs" size="small" v-loading="loading" max-height="480" @row-click="openRun">
          <el-table-column prop="run_no" label="Run No" width="140">
            <template #default="{ row }"><span class="cb-mono">{{ row.run_no }}</span></template>
          </el-table-column>
          <el-table-column prop="agent_name" label="Agent" width="185" show-overflow-tooltip />
          <el-table-column prop="action" label="Action" width="110">
            <template #default="{ row }"><span class="cb-mono">{{ row.action }}</span></template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="row.status === 'SUCCESS' ? 'success' : row.status === 'FAILED' ? 'danger' : 'warning'">
                {{ row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="需要确认" width="90">
            <template #default="{ row }">
              <span :class="row.requires_approval ? 'bad' : 'cb-muted'">{{ row.requires_approval ? '是' : '否' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="执行节点" min-width="240">
            <template #default="{ row }">
              <span class="cb-mono nodes">{{ (row.nodes_executed || []).join(' → ') }}</span>
            </template>
          </el-table-column>
          <el-table-column label="耗时" width="85" align="right">
            <template #default="{ row }">{{ row.duration_ms != null ? row.duration_ms + ' ms' : '—' }}</template>
          </el-table-column>
          <el-table-column label="时间" width="155">
            <template #default="{ row }"><span class="cb-muted">{{ fmt(row.created_at) }}</span></template>
          </el-table-column>
        </el-table>
        <el-pagination class="pager" layout="total, prev, pager, next" :total="total"
          :page-size="pageSize" v-model:current-page="page" @current-change="reload" />
      </div>
    </section>

    <el-drawer v-model="drawer" title="运行详情" size="52%">
      <div v-if="detail" class="detail">
        <div class="detail-head">
          <div>
            <div class="detail-title cb-mono">{{ detail.run_no }}</div>
            <div class="cb-muted">{{ detail.agent_name }} · {{ detail.action }} · {{ detail.graph_version }}</div>
          </div>
          <el-tag :type="detail.status === 'SUCCESS' ? 'success' : 'danger'">{{ detail.status }}</el-tag>
        </div>

        <div class="detail-block">
          <div class="detail-label">执行路径</div>
          <div class="path">
            <span v-for="(n, i) in detail.nodes_executed || []" :key="i" class="path-node"
              :class="{ skill: n.startsWith('step_') }">{{ n }}</span>
          </div>
        </div>

        <div class="detail-block">
          <div class="detail-label">Skill 执行（{{ (detail.skill_executions || []).length }}）</div>
          <el-table :data="detail.skill_executions || []" size="small">
            <el-table-column prop="skill_id" label="Skill" width="200" />
            <el-table-column prop="node" label="节点" width="200" show-overflow-tooltip />
            <el-table-column prop="status" label="状态" width="90" />
            <el-table-column label="耗时" width="90" align="right">
              <template #default="{ row }">{{ row.duration_ms != null ? Math.round(row.duration_ms) + ' ms' : '—' }}</template>
            </el-table-column>
            <el-table-column prop="result_summary" label="结果摘要" min-width="240" show-overflow-tooltip />
          </el-table>
        </div>

        <div class="detail-block">
          <div class="detail-label">消息流（{{ (detail.messages || []).length }}）</div>
          <el-timeline>
            <el-timeline-item v-for="m in detail.messages || []" :key="m.id" :timestamp="m.node || ''" size="normal">
              <div class="msg"><span class="msg-role">{{ m.role }}</span>{{ m.content }}</div>
            </el-timeline-item>
          </el-timeline>
        </div>

        <div class="detail-block">
          <div class="detail-label">输出</div>
          <pre class="json">{{ pretty(detail.output) }}</pre>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import { systemApi } from '@/api'

const graphs = ref<any[]>([])
const runs = ref<any[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const loading = ref(false)
const filterAgent = ref<string | undefined>()
const drawer = ref(false)
const detail = ref<any>(null)

const successCount = computed(() => runs.value.filter((r) => r.status === 'SUCCESS').length)
const failedCount = computed(() => runs.value.filter((r) => r.status === 'FAILED').length)
const confirmCount = computed(() => runs.value.filter((r) => r.requires_approval).length)

function fmt(v?: string) { return v ? v.replace('T', ' ').slice(0, 19) : '—' }
function pretty(v: any) { return v ? JSON.stringify(v, null, 2) : '—' }

async function reload() {
  loading.value = true
  try {
    const res: any = await systemApi.agentRuns({ page: page.value, page_size: pageSize, ...(filterAgent.value ? { agent_id: filterAgent.value } : {}) })
    runs.value = res.items || []
    total.value = res.total || 0
  } finally { loading.value = false }
}

async function openRun(row: any) {
  detail.value = await systemApi.agentRun(row.id)
  drawer.value = true
}

onMounted(async () => {
  graphs.value = await systemApi.agentGraphs()
  await reload()
})
</script>

<style scoped>
.stat-row { display: grid; grid-template-columns: repeat(5, 1fr); gap: 12px; margin-bottom: 12px; }
.stat { padding: 14px 16px; }
.stat-label { font-size: 11.5px; color: var(--cb-text-muted); }
.stat-value { font-size: 22px; font-weight: 650; margin-top: 6px; }
.stat-value.small { font-size: 14px; font-weight: 600; }
.stat-value.ok { color: var(--el-color-success); }
.stat-value.bad { color: var(--el-color-danger); }
.bad { color: var(--el-color-danger); }
.nodes { font-size: 10.5px; color: var(--cb-text-secondary); }
.pager { margin-top: 10px; display: flex; justify-content: flex-end; }
.detail { display: flex; flex-direction: column; gap: 16px; }
.detail-head { display: flex; justify-content: space-between; align-items: center; }
.detail-title { font-size: 15px; font-weight: 650; }
.detail-label { font-size: 11.5px; font-weight: 600; color: var(--cb-text-muted); margin-bottom: 8px; text-transform: uppercase; letter-spacing: .04em; }
.path { display: flex; flex-wrap: wrap; gap: 6px; }
.path-node { font-family: var(--cb-font-mono); font-size: 10.5px; padding: 3px 8px; border-radius: 999px; background: var(--cb-surface-2); border: 1px solid var(--cb-border); }
.path-node.skill { background: var(--el-color-primary-light-9); border-color: var(--el-color-primary-light-7); }
.msg { font-size: 12px; line-height: 1.6; }
.msg-role { display: inline-block; min-width: 66px; font-family: var(--cb-font-mono); font-size: 10px; color: var(--cb-text-muted); }
.json { font-family: var(--cb-font-mono); font-size: 10.5px; line-height: 1.55; background: var(--cb-surface-2); border: 1px solid var(--cb-border); border-radius: 8px; padding: 10px; max-height: 260px; overflow: auto; white-space: pre-wrap; }
</style>
