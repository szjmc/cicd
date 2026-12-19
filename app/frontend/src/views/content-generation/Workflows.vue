<template>
  <div class="cb-page">
    <PageHeader
      title="ComfyUI 工作流"
      description="维护图片与视频生成所使用的工作流；可保存 ComfyUI 分享链接并直接打开，也可编辑配置、停用或删除。"
    >
      <template #actions>
        <el-button
          v-permission="buttonPermissionCode('/content-generation/workflows', 'create-workflow')"
          type="primary"
          @click="openCreate"
        >注册工作流</el-button>
      </template>
    </PageHeader>

    <div class="cb-hint info" style="margin-bottom: 12px">
      粘贴 ComfyUI 页面 Share 生成的链接后，可从列表直接打开对应工作流。分享链接用于打开页面；若要由本应用自动提交生成任务，后端仍需配置 ComfyUI 服务地址，且“配置 JSON”要提供 API 格式的 workflow prompt。
    </div>
    <div class="cb-hint" style="margin-bottom: 12px">
      {{ status?.comfyui?.message }}
    </div>

    <section class="cb-card">
      <div class="cb-card-body tight">
        <el-table :data="flows" size="small" v-loading="loading">
          <el-table-column prop="name" label="名称" min-width="180" show-overflow-tooltip />
          <el-table-column prop="workflow_type" label="类型" width="100" />
          <el-table-column prop="comfyui_workflow_id" label="ComfyUI 工作流 ID" width="190" show-overflow-tooltip />
          <el-table-column label="ComfyUI 分享链接" min-width="170">
            <template #default="{ row }">
              <el-link
                v-if="safeWorkflowUrl(row.workflow_url)"
                :href="safeWorkflowUrl(row.workflow_url)"
                target="_blank"
                rel="noopener noreferrer"
                type="primary"
              >打开分享页</el-link>
              <span v-else class="cb-muted">未设置</span>
            </template>
          </el-table-column>
          <el-table-column label="配置" min-width="200" show-overflow-tooltip>
            <template #default="{ row }">
              <span class="cb-mono">{{ configPreview(row.config) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="启用" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="row.is_active ? 'success' : 'info'">
                {{ row.is_active ? '启用' : '停用' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="135" align="right" fixed="right">
            <template #default="{ row }">
              <el-button
                v-permission="buttonPermissionCode('/content-generation/workflows', 'update-workflow')"
                link size="small" @click="openEdit(row)"
              >编辑</el-button>
              <el-button
                v-permission="buttonPermissionCode('/content-generation/workflows', 'delete-workflow')"
                link size="small" type="danger" @click="removeWorkflow(row)"
              >删除</el-button>
            </template>
          </el-table-column>
        </el-table>
        <EmptyState
          v-if="!loading && !flows.length"
          title="尚未注册工作流"
          description="注册一个图像或视频工作流"
        />
      </div>
    </section>

    <el-dialog
      v-model="dialogVisible"
      :title="editingId !== null ? '编辑 ComfyUI 工作流' : '注册 ComfyUI 工作流'"
      width="540px"
      :close-on-click-modal="false"
      @closed="resetForm"
    >
      <el-form :model="form" label-position="top">
        <el-form-item label="名称">
          <el-input v-model="form.name" maxlength="300" show-word-limit placeholder="例如：商品主图工作流" />
        </el-form-item>
        <el-form-item label="类型">
          <el-select v-model="form.workflow_type" style="width: 100%">
            <el-option label="图像 IMAGE" value="IMAGE" />
            <el-option label="视频 VIDEO" value="VIDEO" />
          </el-select>
        </el-form-item>
        <el-form-item label="ComfyUI 页面分享链接">
          <el-input
            v-model="form.workflow_url"
            type="url"
            maxlength="2048"
            placeholder="粘贴 Share → Copy link 复制的完整链接"
          />
          <div class="cb-muted" style="margin-top: 4px">
            保存后可从列表打开该链接；目前不会从分享页面自动提取 API workflow JSON。
          </div>
        </el-form-item>
        <el-form-item label="ComfyUI 工作流 ID（可选）">
          <el-input v-model="form.comfyui_workflow_id" maxlength="200" placeholder="内部标识或备注" />
        </el-form-item>
        <el-form-item label="配置 JSON">
          <el-input v-model="configText" type="textarea" :rows="7" spellcheck="false" placeholder="{}" />
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="form.is_active" active-text="启用" inactive-text="停用" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button
          v-permission="buttonPermissionCode('/content-generation/workflows', editingId !== null ? 'update-workflow' : 'create-workflow')"
          type="primary"
          :loading="saving"
          @click="saveWorkflow"
        >保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import EmptyState from '@/components/EmptyState.vue'
import { contentApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const flows = ref<any[]>([])
const status = ref<any>(null)
const loading = ref(false)
const saving = ref(false)
const dialogVisible = ref(false)
const editingId = ref<number | null>(null)
const configText = ref('{}')
const form = reactive({
  name: '',
  workflow_type: 'IMAGE',
  workflow_url: '',
  comfyui_workflow_id: '',
  is_active: true
})

function resetForm() {
  editingId.value = null
  form.name = ''
  form.workflow_type = 'IMAGE'
  form.workflow_url = ''
  form.comfyui_workflow_id = ''
  form.is_active = true
  configText.value = '{}'
}

function safeWorkflowUrl(value: unknown): string {
  if (typeof value !== 'string' || !value.trim()) return ''
  try {
    const url = new URL(value)
    return ['http:', 'https:'].includes(url.protocol) ? url.href : ''
  } catch {
    return ''
  }
}

function configPreview(value: unknown) {
  try { return JSON.stringify(value ?? {}) } catch { return '—' }
}

async function load() {
  loading.value = true
  try {
    const [rows, serviceStatus] = await Promise.all([contentApi.workflows(), contentApi.status()])
    flows.value = rows || []
    status.value = serviceStatus
  } catch {
    // 统一 HTTP 拦截器负责显示接口错误。
  } finally {
    loading.value = false
  }
}

function openCreate() {
  resetForm()
  dialogVisible.value = true
}

function openEdit(row: any) {
  resetForm()
  editingId.value = row.id
  form.name = row.name || ''
  form.workflow_type = row.workflow_type || 'IMAGE'
  form.workflow_url = row.workflow_url || ''
  form.comfyui_workflow_id = row.comfyui_workflow_id || ''
  form.is_active = Boolean(row.is_active)
  try {
    configText.value = JSON.stringify(row.config ?? {}, null, 2)
  } catch {
    configText.value = '{}'
  }
  dialogVisible.value = true
}

async function saveWorkflow() {
  const name = form.name.trim()
  if (!name) return ElMessage.warning('请填写工作流名称')

  const workflowUrl = form.workflow_url.trim()
  if (workflowUrl && !safeWorkflowUrl(workflowUrl)) {
    return ElMessage.error('请填写完整的 http 或 https 分享链接')
  }

  let config: Record<string, unknown>
  try {
    const parsed: unknown = JSON.parse(configText.value || '{}')
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return ElMessage.error('配置必须是 JSON 对象')
    }
    config = parsed as Record<string, unknown>
  } catch {
    return ElMessage.error('配置 JSON 格式错误')
  }

  const payload = {
    name,
    workflow_type: form.workflow_type,
    workflow_url: workflowUrl || null,
    comfyui_workflow_id: form.comfyui_workflow_id.trim() || null,
    config,
    is_active: form.is_active
  }

  saving.value = true
  try {
    if (editingId.value !== null) {
      await contentApi.updateWorkflow(editingId.value, payload)
      ElMessage.success('工作流已更新')
    } else {
      await contentApi.createWorkflow(payload)
      ElMessage.success('工作流已注册')
    }
    dialogVisible.value = false
    await load()
  } catch {
    // 统一 HTTP 拦截器负责展示服务端返回的错误。
  } finally {
    saving.value = false
  }
}

async function removeWorkflow(row: any) {
  try {
    await ElMessageBox.confirm(
      `确定删除“${row.name}”吗？已被生成任务引用的工作流会被后端保护，不能物理删除。`,
      '删除工作流',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }

  try {
    await contentApi.deleteWorkflow(row.id)
    ElMessage.success('工作流已删除')
    await load()
  } catch {
    // 统一 HTTP 拦截器负责展示服务端返回的错误。
  }
}

onMounted(() => { void load() })
</script>
