<template>
  <div class="cb-page">
    <PageHeader title="服务状态" description="外部服务未配置时会明确显示，不会把 MOCK 或未接入状态描述为生产可用。">
      <template #actions><el-button @click="load" :loading="loading">刷新</el-button></template>
    </PageHeader>

    <div class="cb-grid cols-3" style="margin-bottom: 12px">
      <div v-for="s in services" :key="s.name" class="cb-card svc-card">
        <div class="svc-head">
          <span class="svc-name">{{ s.name }}</span>
          <el-tag size="small" :type="s.tone">{{ s.label }}</el-tag>
        </div>
        <div class="svc-detail">{{ s.detail }}</div>
      </div>
    </div>

    <section class="cb-card" style="margin-bottom: 12px">
      <div class="cb-card-head">
        <h3 class="cb-card-title">存储拓扑</h3>
        <span class="cb-muted">{{ topology.mode === 'split' ? '双库模式：MySQL 业务主库 + PostgreSQL 分析库' : '单库模式：全部表在一个 PostgreSQL' }}</span>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="topologyRows" size="small">
          <el-table-column prop="name" label="库" width="200" />
          <el-table-column prop="dialect" label="引擎" width="160" />
          <el-table-column label="连通性" width="140">
            <template #default="{ row }">
              <el-tag size="small" :type="row.ok ? 'success' : 'danger'">{{ row.ok ? '可连接' : '不可用' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="scope" label="存放范围" min-width="320" />
        </el-table>
        <div class="cb-muted" style="margin-top: 8px">{{ topology.note || '—' }}</div>
      </div>
    </section>

    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">原始状态</h3></div>
      <div class="cb-card-body"><pre class="cb-pre">{{ JSON.stringify(status, null, 2) }}</pre></div>
    </section>

    <section class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head"><h3 class="cb-card-title">外部连接器</h3></div>
      <div class="cb-card-body tight">
        <el-table :data="connectors" size="small">
          <el-table-column prop="name" label="名称" min-width="180" />
          <el-table-column prop="connector_type" label="类型" width="220" />
          <el-table-column label="状态" width="160">
            <template #default="{ row }"><StatusTag :status="row.status" /></template>
          </el-table-column>
          <el-table-column label="说明" min-width="240">
            <template #default="{ row }">{{ row.config?.note || '—' }}</template>
          </el-table-column>
        </el-table>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import { systemApi } from '@/api'

const status = ref<any>(null)
const connectors = ref<any[]>([])
const loading = ref(false)

const topology = computed(() => status.value?.storage_topology || {})

const topologyRows = computed(() => {
  const t = topology.value || {}
  if (!t.mode || t.mode === 'single') {
    return [{
      name: 'PostgreSQL（单库）',
      dialect: status.value?.database?.driver || 'postgresql',
      ok: true,
      scope: '业务表 + 分析表 + 同步元数据全在一个库里，不需要跨库同步'
    }]
  }
  return [
    {
      name: 'MySQL 业务主库',
      dialect: t.business?.dialect || 'mysql',
      ok: !!t.business?.ok,
      scope: '组织/商品/订单/补货/内容/存储等交易类表（107 张），带完整外键'
    },
    {
      name: 'PostgreSQL 分析库',
      dialect: t.analytics?.dialect || 'postgresql',
      ok: !!t.analytics?.ok,
      scope: '预测/分析宽表/向量切片/同步元数据（19 张对象），不建跨库外键'
    }
  ]
})

const services = computed(() => {
  const s = status.value || {}
  return [
    {
      name: 'LLM 适配器',
      label: s.llm?.is_mock ? 'MOCK 模式' : (s.llm?.is_configured ? '已配置' : '未配置'),
      tone: s.llm?.is_mock ? 'warning' : (s.llm?.is_configured ? 'success' : 'info'),
      detail: `${s.llm?.provider || '—'} · ${s.llm?.model || '—'}${s.llm?.is_mock ? ' · 返回内容为模板生成，非真实模型输出' : ''}`
    },
    {
      name: '向量库',
      label: s.vector_store?.production_ready ? 'Milvus' : '本地适配器',
      tone: s.vector_store?.production_ready ? 'success' : 'warning',
      detail: `请求 ${s.vector_store?.requested_provider || '—'} · 实际 ${s.vector_store?.provider || '—'}`
    },
    {
      name: 'ComfyUI',
      label: s.comfyui?.is_configured ? '已连接' : '未配置',
      tone: s.comfyui?.is_configured ? 'success' : 'info',
      detail: s.comfyui?.message || '—'
    },
    {
      name: '数据库',
      label: topology.value?.mode === 'split' ? '双库（MySQL + PG）' : '单库（PostgreSQL）',
      tone: 'success',
      detail: topology.value?.mode === 'split'
        ? '业务写入 MySQL，分析读 PG；见上方「存储拓扑」'
        : `驱动：${s.database?.driver || '—'}`
    },
    { name: 'Redis', label: '可用（降级为内存）', tone: 'warning', detail: '仅用于缓存/任务状态/限流，不是唯一业务存储' },
    { name: '外部电商平台', label: '未配置', tone: 'info', detail: 'Amazon 邮件中继 / Shopee OpenAPI 需授权后接入' }
  ]
})

async function load() {
  loading.value = true
  try {
    const [s, c] = await Promise.all([systemApi.serviceStatus(), systemApi.connectors()])
    status.value = s
    connectors.value = c
  } finally {
    loading.value = false
  }
}
onMounted(load)
</script>

<style scoped>
.svc-card { padding: 14px 16px; }
.svc-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
.svc-name { font-size: 13px; font-weight: 600; }
.svc-detail { font-size: 11.5px; color: var(--cb-text-secondary); line-height: 1.6; }
</style>
