<template>
  <div class="cb-page">
    <PageHeader title="企业内部库连接"
      description="MySQL / PostgreSQL 只读接入：凭据加密、指定库表、字段映射、增量水位、连接状态与失败记录。默认禁止写入——连接器读写权限位由服务端固定为 SELECT，接口不提供任何写操作。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/datahub/connectors?connector_type=INTERNAL_DB</el-tag>
        <el-tag size="small" type="danger">只读 · 默认禁写</el-tag>
      </template>
      <template #actions>
        <el-button size="small" @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">只读连接器</h3></div>
      <div class="cb-card-body tight">
        <el-table :data="rows" size="small" border>
          <el-table-column prop="name" label="连接器" min-width="185" />
          <el-table-column prop="endpoint" label="连接串" min-width="200" />
          <el-table-column prop="auth_type" label="认证" width="100" />
          <el-table-column label="凭据" width="95">
            <template #default="{ row }">{{ row.has_credential ? row.credential_masked : '未配置' }}</template>
          </el-table-column>
          <el-table-column label="授权状态" width="110">
            <template #default="{ row }">
              <el-tag size="small" :type="row.auth_status === 'AUTHORIZED' ? 'success' : 'info'">{{ authLabel(row.auth_status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="指定库表 / 范围" min-width="185">
            <template #default="{ row }"><span class="mono">{{ JSON.stringify(row.data_scope || {}) }}</span></template>
          </el-table-column>
          <el-table-column label="读写" width="95">
            <template #default><el-tag size="small" type="danger">只读 SELECT</el-tag></template>
          </el-table-column>
          <el-table-column label="最近状态" width="125">
            <template #default="{ row }">
              <span>{{ row.last_sync_status || '未同步' }} · {{ fmt(row.last_sync_at) }}</span>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">接入约束</h3></div>
      <div class="cb-card-body">
        <ul class="rules">
          <li>凭据使用 Fernet 对称加密落库，密钥来自服务端 SECRET_KEY，不在数据库中出现明文。</li>
          <li>连接器只声明表与字段白名单（<code>data_scope.tables</code>），超出白名单的表不参与抽取。</li>
          <li>增量同步依赖水位字段（<code>updated_at</code> / 自增 ID），水位保存在 <code>cursor</code>。</li>
          <li>失败记录写入同步日志（<code>dh_sync_task.error</code> / <code>log</code>），重试策略可配置。</li>
          <li>接口层不存在写入口：写入内部系统需要走独立审批，且不属于数据中心职责。</li>
        </ul>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import { datahubApi } from '@/api'

const rows = ref<any[]>([])
const fmt = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 16) : '—')
const authLabel = (s: string) => (({ AUTHORIZED: '已授权（只读）', PENDING_AUTH: '待授权', NOT_CONFIGURED: '未配置', EXPIRED: '已过期', UNSUPPORTED: '平台未开放' } as any)[s] || s)

async function load () {
  rows.value = (await datahubApi.connectors({ connector_type: 'INTERNAL_DB' })) || []
}
onMounted(load)
</script>

<style scoped>
.mono { font-family: ui-monospace, monospace; font-size: 11px; color: #475569; }
.rules { font-size: 12px; color: #475569; line-height: 1.9; padding-left: 18px; }
code { background: #f1f5f9; padding: 0 4px; border-radius: 3px; }
</style>
