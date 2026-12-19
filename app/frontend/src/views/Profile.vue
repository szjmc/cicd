<template>
  <div class="cb-page">
    <PageHeader title="个人中心" description="查看当前登录账户和权限，并管理账户密码。" />
    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">账户信息</h3></div>
      <div class="cb-card-body">
        <el-descriptions :column="2" border>
          <el-descriptions-item label="用户名">{{ auth.user?.username }}</el-descriptions-item>
          <el-descriptions-item label="显示名称">{{ auth.user?.display_name || '—' }}</el-descriptions-item>
          <el-descriptions-item label="邮箱">{{ auth.user?.email || '—' }}</el-descriptions-item>
          <el-descriptions-item label="组织 ID">{{ auth.user?.org_id }}</el-descriptions-item>
          <el-descriptions-item label="角色">{{ auth.user?.roles?.join('、') || '未分配' }}</el-descriptions-item>
          <el-descriptions-item label="权限">{{ auth.user?.permissions?.join('、') || '未分配' }}</el-descriptions-item>
        </el-descriptions>
      </div>
    </section>
    <section class="cb-card" style="margin-top:16px; max-width:560px">
      <div class="cb-card-head"><h3 class="cb-card-title">修改密码</h3></div>
      <div class="cb-card-body">
        <el-form label-width="90px" @submit.prevent="save">
          <el-form-item label="原密码"><el-input v-model="oldPassword" type="password" show-password autocomplete="current-password" /></el-form-item>
          <el-form-item label="新密码"><el-input v-model="newPassword" type="password" show-password autocomplete="new-password" /></el-form-item>
          <el-form-item label="确认新密码"><el-input v-model="confirmPassword" type="password" show-password autocomplete="new-password" /></el-form-item>
          <el-form-item><el-button type="primary" :loading="saving" @click="save">修改密码</el-button></el-form-item>
        </el-form>
      </div>
    </section>
  </div>
</template>
<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { authApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
const auth = useAuthStore()
const oldPassword = ref(''), newPassword = ref(''), confirmPassword = ref('')
const saving = ref(false)
async function save() {
  if (!oldPassword.value || newPassword.value.length < 8) return ElMessage.warning('请输入原密码，新密码至少 8 位')
  if (newPassword.value !== confirmPassword.value) return ElMessage.warning('两次输入的新密码不一致')
  saving.value = true
  try {
    await authApi.changePassword(oldPassword.value, newPassword.value)
    oldPassword.value = ''; newPassword.value = ''; confirmPassword.value = ''
    ElMessage.success('密码已修改')
  } finally { saving.value = false }
}
</script>
