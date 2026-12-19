<template>
  <div class="cb-page">
    <PageHeader
      title="组织机构管理"
      description="组织即租户边界：用户、订单、补货、预测等数据全部按 org_id 隔离。新建组织属跨租户操作，仅超级管理员可执行；组织管理员只能维护自己所属组织。"
    >
      <template #actions>
        <el-button @click="load" :loading="loading"><el-icon><Refresh /></el-icon><span style="margin-left: 5px">刷新</span></el-button>
        <el-button v-permission="buttonPermissionCode('/system/organizations', 'manage-organizations')" type="primary" :disabled="!canCreate" @click="openCreate">
          <el-icon><Plus /></el-icon><span style="margin-left: 5px">新建组织</span>
        </el-button>
      </template>
    </PageHeader>

    <div v-if="!canCreate" class="cb-hint info" style="margin-bottom: 16px">
      当前账号没有 <span class="cb-mono">system:admin</span> 权限，只能查看组织列表并维护自己所属组织（不能新建组织、不能停用自己所在组织）。
    </div>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">组织列表<el-tag size="small" effect="light" type="info">{{ orgs.length }}</el-tag></h3>
        <span class="cb-muted">编码（code）是登录时用于区分租户的唯一标识</span>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="orgs" size="small" v-loading="loading">
          <el-table-column prop="id" label="ID" width="70" align="center" />
          <el-table-column prop="code" label="组织编码" width="200">
            <template #default="{ row }">
              <span class="cb-mono">{{ row.code }}</span>
              <el-tag v-if="row.id === myOrgId" size="small" effect="light" class="mine">当前组织</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="name" label="组织名称" min-width="200" />
          <el-table-column label="状态" width="110" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="row.is_active ? 'success' : 'info'" effect="light">
                {{ row.is_active ? '启用' : '停用' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="created_at" label="创建时间" width="190">
            <template #default="{ row }">{{ fmt(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="180" align="right">
            <template #default="{ row }">
              <el-button v-permission="buttonPermissionCode('/system/organizations', 'manage-organizations')" size="small" text type="primary" :disabled="!canEdit(row)" @click="openEdit(row)">编辑</el-button>
              <el-button
                v-permission="buttonPermissionCode('/system/organizations', 'manage-organizations')"
                size="small" text
                :type="row.is_active ? 'warning' : 'success'"
                :disabled="!canEdit(row) || (!row.is_active === false && row.id === myOrgId)"
                @click="toggle(row)"
              >{{ row.is_active ? '停用' : '启用' }}</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <el-dialog v-model="createVisible" title="新建组织" width="460px">
      <el-form label-position="top">
        <el-form-item label="组织名称">
          <el-input v-model="createForm.name" placeholder="例如：华东事业部" />
        </el-form-item>
        <el-form-item label="组织编码（登录时使用，创建后不可改）">
          <el-input v-model="createForm.code" placeholder="例如：EAST_ORG" class="cb-mono" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/system/organizations', 'manage-organizations')" type="primary" :loading="saving" @click="create">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="editVisible" :title="`编辑组织 · ${editForm.code}`" width="460px">
      <el-form label-position="top">
        <el-form-item label="组织名称">
          <el-input v-model="editForm.name" />
        </el-form-item>
        <el-form-item label="状态">
          <el-switch v-model="editForm.is_active" active-text="启用" inactive-text="停用" :disabled="editForm.id === myOrgId" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/system/organizations', 'manage-organizations')" type="primary" :loading="saving" @click="saveEdit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { systemApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { buttonPermissionCode } from '@/router/menu'

const auth = useAuthStore()
const loading = ref(false)
const saving = ref(false)
const orgs = ref<any[]>([])
const isSuper = computed(() => auth.has('system:admin'))
const canCreate = computed(() => isSuper.value)
const myOrgId = computed(() => auth.user?.org_id)

const createVisible = ref(false)
const createForm = ref({ name: '', code: '' })
const editVisible = ref(false)
const editForm = ref<any>({ id: 0, code: '', name: '', is_active: true })

function canEdit(row: any) {
  return isSuper.value || row.id === myOrgId.value
}

function fmt(v: any) {
  if (!v) return '—'
  return String(v).replace('T', ' ').slice(0, 19)
}

function openCreate() {
  createForm.value = { name: '', code: '' }
  createVisible.value = true
}

function openEdit(row: any) {
  editForm.value = { ...row }
  editVisible.value = true
}

async function create() {
  if (!createForm.value.name.trim() || !createForm.value.code.trim()) {
    ElMessage.warning('组织名称与编码必填')
    return
  }
  saving.value = true
  try {
    await systemApi.createOrg({ name: createForm.value.name.trim(), code: createForm.value.code.trim() })
    ElMessage.success('组织已创建')
    createVisible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '创建失败')
  } finally {
    saving.value = false
  }
}

async function saveEdit() {
  saving.value = true
  try {
    await systemApi.updateOrg(editForm.value.id, {
      name: editForm.value.name,
      is_active: editForm.value.is_active
    })
    ElMessage.success('已保存')
    editVisible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function toggle(row: any) {
  try {
    await systemApi.updateOrg(row.id, { is_active: !row.is_active })
    ElMessage.success(row.is_active ? '已停用' : '已启用')
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '操作失败')
  }
}

async function load() {
  loading.value = true
  try {
    orgs.value = (await systemApi.organizations()) || []
  } finally {
    loading.value = false
  }
}
onMounted(load)
</script>

<style scoped>
.mine { margin-left: 8px; }
</style>
