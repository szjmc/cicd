<template>
  <div class="cb-page">
    <PageHeader
      title="用户角色分配"
      description="给用户分配一个或多个角色，权限由角色携带。保存后立即生效（下次请求即按新角色鉴权），每次变更写入系统操作日志。"
    >
      <template #actions>
        <el-input v-model="keyword" placeholder="搜索用户名 / 姓名" clearable style="width: 220px">
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <el-button @click="load" :loading="loading"><el-icon><Refresh /></el-icon><span style="margin-left: 5px">刷新</span></el-button>
      </template>
    </PageHeader>

    <div class="cb-grid cols-4 kpi-row">
      <StatTile icon="User" label="本组织用户" :value="users.length" sub="分页接口返回总数" />
      <StatTile icon="Avatar" label="已分配角色" :value="assignedCount" sub="至少有一个角色" :tone="assignedCount === users.length ? 'success' : 'warning'" />
      <StatTile icon="Key" label="可用角色" :value="roles.length" sub="来自 /roles 接口" />
      <StatTile icon="Warning" label="未分配角色" :value="users.length - assignedCount" :tone="users.length - assignedCount ? 'warning' : 'success'" sub="无角色 = 登录后看不到业务菜单" />
    </div>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">用户列表<el-tag size="small" effect="light" type="info">{{ filtered.length }} 条</el-tag></h3>
        <span class="cb-muted">点击「分配角色」修改，保存会对该用户立即生效</span>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="filtered" size="small" v-loading="loading">
          <el-table-column prop="id" label="#" width="56" align="center" />
          <el-table-column prop="username" label="用户名" width="150">
            <template #default="{ row }"><span class="cb-mono">{{ row.username }}</span></template>
          </el-table-column>
          <el-table-column prop="display_name" label="姓名" min-width="110" />
          <el-table-column prop="email" label="邮箱" min-width="170" show-overflow-tooltip>
            <template #default="{ row }">{{ row.email || '—' }}</template>
          </el-table-column>
          <el-table-column label="当前角色" min-width="240">
            <template #default="{ row }">
              <template v-if="row.roles.length">
                <el-tag v-for="r in row.roles" :key="r" size="small" effect="light" class="role-tag">{{ roleName(r) }}</el-tag>
              </template>
              <span v-else class="warn-text">未分配</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="100" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="row.is_active ? 'success' : 'info'" effect="light">
                {{ row.is_active ? '启用' : '停用' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="110" align="right">
            <template #default="{ row }">
              <el-button v-permission="buttonPermissionCode('/system/user-roles', 'assign-user-roles')" size="small" text type="primary" @click="openAssign(row)">分配角色</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <el-dialog v-model="visible" :title="`分配角色 · ${current?.username || ''}`" width="520px">
      <div class="dlg-tip cb-hint info">
        角色决定权限集合；保存即以 <strong>PUT /users/{id}/roles</strong> 覆盖写入（不是增量追加）。
      </div>
      <el-checkbox-group v-model="picked" class="role-picker">
        <label v-for="r in roles" :key="r.code" class="role-option" :class="{ on: picked.includes(r.code) }">
          <el-checkbox :value="r.code" class="role-check">
            <span class="role-name">{{ r.name }}</span>
            <span class="role-code cb-mono">{{ r.code }}</span>
            <span class="role-perm">{{ r.permissions.length }} 项权限</span>
          </el-checkbox>
        </label>
      </el-checkbox-group>
      <template #footer>
        <el-button @click="visible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/system/user-roles', 'assign-user-roles')" type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import { systemApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const loading = ref(false)
const saving = ref(false)
const users = ref<any[]>([])
const roles = ref<any[]>([])
const keyword = ref('')
const visible = ref(false)
const current = ref<any>(null)
const picked = ref<string[]>([])

const filtered = computed(() => {
  const k = keyword.value.trim().toLowerCase()
  if (!k) return users.value
  return users.value.filter((u) =>
    `${u.username} ${u.display_name || ''} ${u.email || ''}`.toLowerCase().includes(k)
  )
})
const assignedCount = computed(() => users.value.filter((u) => (u.roles || []).length).length)

function roleName(code: string) {
  return roles.value.find((r) => r.code === code)?.name || code
}

async function load() {
  loading.value = true
  try {
    const [u, r] = await Promise.all([
      systemApi.users({ page: 1, page_size: 100 }),
      systemApi.roles()
    ])
    users.value = u?.items || []
    roles.value = r || []
  } finally {
    loading.value = false
  }
}

function openAssign(row: any) {
  current.value = row
  picked.value = [...(row.roles || [])]
  visible.value = true
}

async function save() {
  if (!current.value) return
  saving.value = true
  try {
    await systemApi.setUserRoles(current.value.id, picked.value)
    ElMessage.success('角色已更新，立即生效')
    visible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.kpi-row { margin-bottom: 16px; }
.role-tag { margin-right: 6px; }
.warn-text { color: var(--cb-warning); font-size: 12px; }
.dlg-tip { margin-bottom: 12px; }
.role-picker { display: flex; flex-direction: column; gap: 8px; width: 100%; }
.role-option {
  border: 1px solid var(--cb-border); border-radius: var(--cb-radius-md);
  padding: 10px 12px; cursor: pointer; transition: all 0.15s ease; background: var(--cb-surface-soft);
}
.role-option:hover { border-color: #cbdcff; }
.role-option.on { border-color: var(--cb-primary); background: var(--cb-primary-soft-2); }
.role-check { width: 100%; }
.role-name { font-weight: 600; font-size: 12.5px; }
.role-code { margin-left: 8px; color: var(--cb-text-muted); }
.role-perm { margin-left: 8px; font-size: 11px; color: var(--cb-text-muted); }
</style>
