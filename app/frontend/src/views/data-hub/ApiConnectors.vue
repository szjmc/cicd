<template>
  <div class="cb-page">
    <PageHeader title="API 连接器中心"
      description="OAuth / API Key 凭据加密存储，只回显掩码；授权状态、端点、范围、分页、增量与全量、频率、限流、重试、日志、过期提醒一屏可见。未授权或平台未开放的能力，一律显示为「未授权 / 未开放」，不会显示成已实现。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/datahub/connectors</el-tag>
        <el-tag size="small" type="danger">未授权不得同步</el-tag>
      </template>
      <template #actions>
        <el-button size="small" @click="load">刷新</el-button>
        <el-button v-permission="buttonPermissionCode('/data-hub/connectors', 'manage-connectors')" size="small" type="primary" @click="dlg = true">新增连接器</el-button>
      </template>
    </PageHeader>

    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">连接器</h3>
        <span class="hint">凭据仅存密文（Fernet），接口只返回掩码末 4 位</span></div>
      <div class="cb-card-body tight">
        <el-table :data="rows" size="small" border>
          <el-table-column prop="name" label="连接器" min-width="185" />
          <el-table-column label="平台能力" width="125">
            <template #default="{ row }">
              <el-tag size="small" :type="row.platform?.api_capability === 'NONE' ? 'danger' : row.platform?.api_capability === 'OPEN' ? 'success' : 'warning'">
                {{ capabilityLabel(row.platform?.api_capability) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="授权状态" width="115">
            <template #default="{ row }">
              <el-tag size="small" :type="row.auth_status === 'AUTHORIZED' ? 'success' : row.auth_status === 'UNSUPPORTED' ? 'danger' : 'info'">
                {{ authLabel(row.auth_status) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="凭据" width="90">
            <template #default="{ row }">{{ row.has_credential ? row.credential_masked : '未配置' }}</template>
          </el-table-column>
          <el-table-column prop="auth_type" label="认证" width="85" />
          <el-table-column label="同步模式" width="100">
            <template #default="{ row }">{{ row.sync_mode }} · {{ row.sync_frequency || '—' }}</template>
          </el-table-column>
          <el-table-column label="范围" min-width="150">
            <template #default="{ row }">
              <span class="scope">{{ JSON.stringify(row.data_scope || {}) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="限流" width="76">
            <template #default="{ row }">{{ row.rate_limit_per_min || '—' }}/min</template>
          </el-table-column>
          <el-table-column label="操作" width="165">
            <template #default="{ row }">
              <el-button v-permission="buttonPermissionCode('/data-hub/connectors', 'manage-connectors')" size="small" text :disabled="row.auth_status === 'AUTHORIZED' || row.auth_status === 'UNSUPPORTED'" @click="authorize(row)">授权</el-button>
              <el-button v-permission="buttonPermissionCode('/data-hub/connectors', 'manage-connectors')" size="small" text @click="sync(row)">同步</el-button>
              <el-button size="small" text @click="showTasks(row)">日志</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <section v-if="lastSync" class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">最近一次同步结果</h3>
        <el-tag size="small" :type="lastSync.status === 'SUCCESS' ? 'success' : 'danger'">{{ lastSync.status }}</el-tag></div>
      <div class="cb-card-body">
        <div class="kv"><span>拉取/新建/跳过</span><b>{{ lastSync.pulled }} / {{ lastSync.created }} / {{ lastSync.skipped }}</b></div>
        <div class="kv"><span>阻断原因</span><b>{{ lastSync.blocked_reason || '—' }}</b></div>
        <div class="kv"><span>适配器说明</span><b>{{ lastSync.log?.note || '—' }}</b></div>
        <div class="kv"><span>生效范围</span><b>{{ JSON.stringify(lastSync.log?.scope || {}) }}</b></div>
      </div>
    </section>

    <section v-if="tasks.length" class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">同步日志</h3></div>
      <div class="cb-card-body tight">
        <el-table :data="tasks" size="small" border>
          <el-table-column prop="id" label="#" width="60" />
          <el-table-column prop="sync_type" label="类型" width="110" />
          <el-table-column label="状态" width="110">
            <template #default="{ row }"><el-tag size="small" :type="row.status === 'SUCCESS' ? 'success' : row.status === 'BLOCKED' ? 'danger' : 'warning'">{{ row.status }}</el-tag></template>
          </el-table-column>
          <el-table-column label="拉取/新建/跳过" width="150"><template #default="{ row }">{{ row.pulled }}/{{ row.created }}/{{ row.skipped }}</template></el-table-column>
          <el-table-column prop="blocked_reason" label="说明" min-width="220" />
          <el-table-column label="开始" width="140"><template #default="{ row }">{{ fmt(row.started_at) }}</template></el-table-column>
        </el-table>
      </div>
    </section>

    <el-dialog v-model="dlg" title="新增连接器" width="640px">
      <el-form :model="form" label-width="120px" size="small">
        <el-form-item label="名称"><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="类型">
          <el-select v-model="form.connector_type" style="width: 100%">
            <el-option label="平台官方 API" value="PLATFORM_API" />
            <el-option label="第三方 API" value="THIRD_PARTY_API" />
            <el-option label="OAuth 授权" value="OAUTH" />
            <el-option label="企业内部库（只读）" value="INTERNAL_DB" />
          </el-select>
        </el-form-item>
        <el-form-item label="平台">
          <el-select v-model="form.platform_id" style="width: 100%">
            <el-option v-for="p in platforms" :key="p.id" :label="`${p.name}（${capabilityLabel(p.api_capability)}）`" :value="p.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="认证方式">
          <el-select v-model="form.auth_type" style="width: 100%">
            <el-option label="OAuth" value="OAUTH" /><el-option label="API Key" value="API_KEY" />
            <el-option label="库账号密码" value="DB_PASSWORD" />
          </el-select>
        </el-form-item>
        <el-form-item label="凭据"><el-input v-model="form.credential" type="password" show-password placeholder="加密存储，接口只回显末 4 位" /></el-form-item>
        <el-form-item label="端点"><el-input v-model="form.endpoint" /></el-form-item>
        <el-form-item label="授权范围"><el-input v-model="scopesText" placeholder="逗号分隔，如 catalog.items.read, pricing.read" /></el-form-item>
        <el-form-item label="数据范围"><el-input v-model="scopeText" type="textarea" :rows="2" placeholder='JSON，如 {"country":"US","category":"Home & Kitchen"}' /></el-form-item>
        <el-form-item label="同步模式">
          <el-select v-model="form.sync_mode" style="width: 100%">
            <el-option label="INCREMENTAL（增量）" value="INCREMENTAL" /><el-option label="FULL（全量）" value="FULL" />
          </el-select>
        </el-form-item>
        <el-form-item label="频率"><el-input v-model="form.sync_frequency" placeholder="hourly / daily / cron" /></el-form-item>
        <el-form-item label="限流"><el-input-number v-model="form.rate_limit_per_min" :min="1" :max="10000" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlg = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/data-hub/connectors', 'manage-connectors')" size="small" type="primary" :loading="busy" @click="create">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { datahubApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const rows = ref<any[]>([])
const platforms = ref<any[]>([])
const tasks = ref<any[]>([])
const lastSync = ref<any>(null)
const dlg = ref(false)
const busy = ref(false)
const scopesText = ref('catalog.items.read')
const scopeText = ref('{"country":"US"}')
const form = reactive<any>({ name: '', connector_type: 'PLATFORM_API', platform_id: null, auth_type: 'API_KEY', credential: '', endpoint: '', sync_mode: 'INCREMENTAL', sync_frequency: 'daily', rate_limit_per_min: 60 })

const fmt = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 16) : '—')
const authLabel = (s: string) => (({ AUTHORIZED: '已授权', PENDING_AUTH: '待授权', NOT_CONFIGURED: '未配置', EXPIRED: '已过期', REVOKED: '已吊销', UNSUPPORTED: '平台未开放' } as any)[s] || s)
const capabilityLabel = (s?: string) => (({ OPEN: '开放 API', PARTNER_ONLY: '需合作授权', NONE: '未开放', UNKNOWN: '未知' } as any)[s || 'UNKNOWN'])

async function load () {
  const [c, p] = await Promise.all([datahubApi.connectors(), datahubApi.platforms()])
  rows.value = c || []
  platforms.value = p || []
}
async function authorize (row: any) {
  try {
    await datahubApi.authorize(row.id)
    ElMessage.success('授权成功')
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '授权失败')
  }
}
async function sync (row: any) {
  busy.value = true
  try {
    const r = await datahubApi.sync(row.id)
    lastSync.value = r
    tasks.value = await datahubApi.syncTasks(row.id)
    if (r.status === 'BLOCKED') ElMessage.warning(`已阻断：${r.blocked_reason}`)
    else ElMessage.success(`同步完成，拉取 ${r.pulled} 条`)
    await load()
  } finally { busy.value = false }
}
async function showTasks (row: any) {
  tasks.value = await datahubApi.syncTasks(row.id)
  lastSync.value = tasks.value[0] ? { ...tasks.value[0], log: tasks.value[0].log } : null
}
async function create () {
  if (!form.name) return ElMessage.warning('名称必填')
  busy.value = true
  try {
    let data_scope: any = {}
    try { data_scope = scopeText.value ? JSON.parse(scopeText.value) : {} } catch { return ElMessage.error('数据范围必须是合法 JSON') }
    await datahubApi.createConnector({
      ...form,
      api_scopes: scopesText.value.split(',').map((s) => s.trim()).filter(Boolean),
      data_scope
    })
    ElMessage.success('已创建（未授权状态）')
    dlg.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '创建失败')
  } finally { busy.value = false }
}
onMounted(load)
</script>

<style scoped>
.hint { font-size: 12px; color: #94a3b8; }
.scope { font-family: ui-monospace, monospace; font-size: 11px; color: #64748b; }
.kv { display: flex; gap: 10px; font-size: 12px; padding: 4px 0; border-bottom: 1px dashed #eef1f4; }
.kv span { width: 130px; color: #94a3b8; }
</style>
