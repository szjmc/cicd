<template>
  <div class="cb-page">
    <PageHeader
      title="模拟应用系统"
      description="外部应用接入登记表：记录第三方系统（邮件中继 / 电商 OpenAPI / ComfyUI 等）的接入类型、状态与配置。这里只维护「登记信息」，是否真正可用由「服务状态」页的真实探测结果决定。"
    >
      <template #actions>
        <el-button @click="load" :loading="loading"><el-icon><Refresh /></el-icon><span style="margin-left: 5px">刷新</span></el-button>
        <el-button v-permission="buttonPermissionCode('/system/connectors', 'manage-system-connectors')" type="primary" @click="openCreate">
          <el-icon><Plus /></el-icon><span style="margin-left: 5px">登记接入</span>
        </el-button>
      </template>
    </PageHeader>

    <div class="cb-grid cols-4 kpi-row">
      <StatTile icon="Connection" label="接入总数" :value="rows.length" sub="来自 external_connections" />
      <StatTile icon="CircleCheck" label="已配置" :value="countBy('CONFIGURED')" sub="登记为可用" :tone="countBy('CONFIGURED') ? 'success' : 'default'" />
      <StatTile icon="Warning" label="未配置" :value="countBy('NOT_CONFIGURED')" sub="缺凭证或未接入" :tone="countBy('NOT_CONFIGURED') ? 'warning' : 'success'" />
      <StatTile icon="Close" label="停用 / 降级" :value="countBy('DISABLED') + countBy('DEGRADED')" sub="不参与同步" />
    </div>

    <div class="cb-hint info" style="margin-bottom: 16px">
      <strong>为什么还叫「模拟」：</strong>当前部署里这些外部系统多数未接真账号（见「服务状态」），业务侧用 MOCK 适配器跑通链路。登记表本身是真实的数据库记录（<span class="cb-mono">external_connections</span>），不会因为没接真凭证就伪造成「已连接」。
    </div>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">接入清单<el-tag size="small" effect="light" type="info">{{ rows.length }}</el-tag></h3>
        <span class="cb-muted">同一接入类型只能登记一条（可以编辑，不要重复建）</span>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="rows" size="small" v-loading="loading">
          <el-table-column prop="id" label="ID" width="76" align="center" />
          <el-table-column prop="name" label="名称" min-width="175" />
          <el-table-column prop="connector_type" label="接入类型" width="195">
            <template #default="{ row }"><span class="cb-mono">{{ row.connector_type }}</span></template>
          </el-table-column>
          <el-table-column label="状态" width="130" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="statusType(row.status)" effect="light">{{ statusLabel(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="配置" min-width="215">
            <template #default="{ row }">
              <span class="cb-mono cfg">{{ configText(row.config) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="最近同步" width="165">
            <template #default="{ row }">{{ fmt(row.last_sync_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="145" align="right">
            <template #default="{ row }">
              <el-button v-permission="buttonPermissionCode('/system/connectors', 'manage-system-connectors')" size="small" text type="primary" @click="openEdit(row)">编辑</el-button>
              <el-button v-permission="buttonPermissionCode('/system/connectors', 'manage-system-connectors')" size="small" text type="danger" @click="remove(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <el-dialog v-model="visible" :title="editing ? `编辑接入 · ${form.connector_type}` : '登记接入'" width="520px">
      <el-form label-position="top">
        <el-form-item label="名称">
          <el-input v-model="form.name" placeholder="例如：Shopee OpenAPI" />
        </el-form-item>
        <el-form-item label="接入类型（大写下划线，登记后不可改）">
          <el-input v-model="form.connector_type" :disabled="editing" placeholder="例如：SHOPEE_OPENAPI" class="cb-mono" />
        </el-form-item>
        <el-form-item label="登记状态">
          <el-select v-model="form.status" style="width: 100%">
            <el-option value="NOT_CONFIGURED" label="NOT_CONFIGURED · 未配置" />
            <el-option value="CONFIGURED" label="CONFIGURED · 已配置" />
            <el-option value="DEGRADED" label="DEGRADED · 降级" />
            <el-option value="DISABLED" label="DISABLED · 停用" />
          </el-select>
          <div class="cb-muted" style="font-size: 11px; margin-top: 4px">
            这里只登记「我们认为它配置好了」；真实连通性以「服务状态」页的探测结果为准。
          </div>
        </el-form-item>
        <el-form-item label="配置（JSON，可留空）">
          <el-input v-model="configTextInput" type="textarea" :rows="4" class="cb-mono"
                    placeholder='{"endpoint": "https://..."}' />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="visible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/system/connectors', 'manage-system-connectors')" type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import { systemApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const loading = ref(false)
const saving = ref(false)
const rows = ref<any[]>([])
const visible = ref(false)
const editing = ref(false)
const form = ref<any>({ name: '', connector_type: '', status: 'NOT_CONFIGURED' })
const configTextInput = ref('')

const countBy = (s: string) => rows.value.filter((r) => r.status === s).length

const STATUS_LABEL: Record<string, string> = {
  NOT_CONFIGURED: '未配置',
  CONFIGURED: '已配置',
  DEGRADED: '降级',
  DISABLED: '停用'
}
const statusLabel = (s: string) => STATUS_LABEL[s] || s
const statusType = (s: string) =>
  ({ CONFIGURED: 'success', NOT_CONFIGURED: 'warning', DEGRADED: 'warning', DISABLED: 'info' } as any)[s] || 'info'

function configText(c: any) {
  if (!c || !Object.keys(c).length) return '—'
  try { return JSON.stringify(c) } catch { return '—' }
}
function fmt(v: any) {
  if (!v) return '—'
  return String(v).replace('T', ' ').slice(0, 19)
}

function openCreate() {
  editing.value = false
  form.value = { name: '', connector_type: '', status: 'NOT_CONFIGURED' }
  configTextInput.value = ''
  visible.value = true
}

function openEdit(row: any) {
  editing.value = true
  form.value = { ...row }
  configTextInput.value = row.config && Object.keys(row.config).length ? JSON.stringify(row.config, null, 2) : ''
  visible.value = true
}

async function save() {
  if (!form.value.name?.trim() || !form.value.connector_type?.trim()) {
    ElMessage.warning('名称与接入类型必填')
    return
  }
  let cfg: any = {}
  if (configTextInput.value.trim()) {
    try {
      cfg = JSON.parse(configTextInput.value)
    } catch {
      ElMessage.error('配置不是合法 JSON')
      return
    }
  }
  saving.value = true
  try {
    if (editing.value) {
      await systemApi.updateConnector(form.value.id, {
        name: form.value.name, status: form.value.status, config: cfg
      })
      ElMessage.success('接入已更新')
    } else {
      await systemApi.createConnector({
        name: form.value.name.trim(),
        connector_type: form.value.connector_type.trim().toUpperCase(),
        status: form.value.status,
        config: cfg
      })
      ElMessage.success('接入已登记')
    }
    visible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function remove(row: any) {
  try {
    await ElMessageBox.confirm(`确认删除接入「${row.name}」？删除后同步任务将不再引用它。`, '删除确认', {
      type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消'
    })
  } catch {
    return
  }
  try {
    await systemApi.deleteConnector(row.id)
    ElMessage.success('已删除')
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '删除失败')
  }
}

async function load() {
  loading.value = true
  try {
    rows.value = (await systemApi.connectors()) || []
  } finally {
    loading.value = false
  }
}
onMounted(load)
</script>

<style scoped>
.kpi-row { margin-bottom: 16px; }
.cfg { font-size: 11px; color: var(--cb-text-secondary); }
</style>
