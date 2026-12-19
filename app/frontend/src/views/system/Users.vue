<template>
  <div class="cb-page">
    <PageHeader title="用户管理" description="组织内用户与角色分配。所有用户属于当前登录组织，服务端从认证上下文取 org_id，不接受前端传入。">
      <template #actions><el-button v-permission="buttonPermissionCode('/system/users', 'create-user')" type="primary" @click="dialogVisible = true">新增用户</el-button></template>
    </PageHeader>

    <section class="cb-card">
      <div class="cb-card-body tight">
        <el-table :data="rows.items" size="small">
          <el-table-column prop="id" label="#" width="56" />
          <el-table-column prop="username" label="用户名" width="140" />
          <el-table-column prop="display_name" label="显示名" width="150" />
          <el-table-column prop="email" label="邮箱" min-width="180" />
          <el-table-column label="角色" min-width="160">
            <template #default="{ row }">
              <el-tag v-for="r in row.roles" :key="r" size="small" style="margin-right: 4px">{{ r }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="110">
            <template #default="{ row }">
              <el-switch v-permission="buttonPermissionCode('/system/users', 'toggle-user')" :model-value="row.is_active" @change="(v:boolean)=>toggle(row, v)" />
            </template>
          </el-table-column>
          <el-table-column label="最近登录" width="180">
            <template #default="{ row }">{{ row.last_login_at ? new Date(row.last_login_at).toLocaleString() : '—' }}</template>
          </el-table-column>
        </el-table>
        <div class="pager">
          <el-pagination background layout="total, prev, pager, next" :total="rows.total" :page-size="20" />
        </div>
      </div>
    </section>

    <el-dialog v-model="dialogVisible" title="新增用户" width="480px">
      <el-form label-position="top">
        <el-form-item label="用户名"><el-input v-model="form.username" /></el-form-item>
        <el-form-item label="初始密码（≥8 位）"><el-input v-model="form.password" type="password" show-password /></el-form-item>
        <el-form-item label="显示名"><el-input v-model="form.display_name" /></el-form-item>
        <el-form-item label="邮箱"><el-input v-model="form.email" /></el-form-item>
        <el-form-item label="角色">
          <el-select v-model="form.role_codes" multiple style="width: 100%">
            <el-option v-for="r in roles" :key="r.code" :label="`${r.name} (${r.code})`" :value="r.code" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/system/users', 'create-user')" type="primary" @click="create">创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { systemApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const rows = ref<any>({ items: [], total: 0 })
const roles = ref<any[]>([])
const dialogVisible = ref(false)
const form = reactive({ username: '', password: '', display_name: '', email: '', role_codes: [] as string[] })

async function load() {
  rows.value = await systemApi.users({ page: 1, page_size: 20 })
}
async function toggle(row: any, v: boolean) {
  await systemApi.toggleUser(row.id, v)
  ElMessage.success(`用户已${v ? '启用' : '停用'}`)
  await load()
}
async function create() {
  if (!form.username || form.password.length < 8) return ElMessage.warning('用户名必填，密码至少 8 位')
  await systemApi.createUser({ ...form })
  ElMessage.success('用户已创建')
  dialogVisible.value = false
  await load()
}
onMounted(async () => {
  roles.value = await systemApi.roles()
  await load()
})
</script>

<style scoped>
.pager { display: flex; justify-content: flex-end; padding: 10px 14px; }
</style>
