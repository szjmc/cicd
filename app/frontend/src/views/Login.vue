<template>
  <div class="login-wrap">
    <div class="login-card">
      <div class="login-brand">
        <div class="mark">CB</div>
        <div>
          <h1>CrossBorder AI Hub</h1>
          <p>AI 跨境电商中枢平台 · 多组织 · RBAC · 七大 Agent</p>
        </div>
      </div>

      <el-form :model="form" label-position="top" @submit.prevent="submit">
        <el-form-item label="组织编码（可选）">
          <el-input v-model="form.orgCode" placeholder="留空则按用户名匹配，如 DEMO_ORG" clearable />
        </el-form-item>
        <el-form-item label="用户名">
          <el-input v-model="form.username" placeholder="admin" />
        </el-form-item>
        <el-form-item label="密码">
          <el-input v-model="form.password" type="password" show-password placeholder="••••••••"
                    @keyup.enter="submit" />
        </el-form-item>
        <el-button type="primary" class="submit" :loading="loading" @click="submit">登 录</el-button>
      </el-form>

      <div class="accounts">
        <div class="accounts-title">演示账号（MOCK 数据环境）</div>
        <div class="account-list">
          <button v-for="a in accounts" :key="a.u" class="account" @click="fill(a)">
            <strong>{{ a.name }}</strong><span>{{ a.u }} / {{ a.p }}</span>
          </button>
        </div>
      </div>
      <p class="notice">生产环境请替换默认密码，并通过环境变量配置模型与数据库连接。</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()
const loading = ref(false)
const form = ref({ username: '', password: '', orgCode: '' })

const accounts = [
  { name: '超级管理员', u: 'admin', p: 'admin123456' },
  { name: '组织管理员', u: 'orgadmin', p: 'orgadmin123' },
  { name: '运营人员', u: 'operator', p: 'operator123' },
  { name: '客服人员', u: 'cs_agent', p: 'cs_agent123' },
  { name: '数据分析', u: 'analyst', p: 'analyst123' },
  { name: '采购人员', u: 'purchaser', p: 'purchaser123' },
  { name: '只读人员', u: 'viewer', p: 'viewer123' }
]

function fill(a: { u: string; p: string }) {
  form.value.username = a.u
  form.value.password = a.p
}

async function submit() {
  if (!form.value.username || !form.value.password) {
    ElMessage.warning('请输入用户名和密码')
    return
  }
  loading.value = true
  try {
    await auth.login(form.value.username, form.value.password, form.value.orgCode || undefined)
    ElMessage.success('登录成功')
    router.push((route.query.redirect as string) || '/')
  } catch {
    /* interceptor already shows the error */
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-wrap {
  min-height: 100vh; display: flex; align-items: center; justify-content: center;
  padding: 32px 20px; position: relative; overflow: hidden;
  background:
    radial-gradient(900px 480px at 12% -8%, #e3edff 0%, rgba(227, 237, 255, 0) 62%),
    radial-gradient(760px 420px at 92% 108%, #ece7ff 0%, rgba(236, 231, 255, 0) 60%),
    var(--cb-bg);
}
.login-wrap::before,
.login-wrap::after {
  content: ''; position: absolute; border-radius: 50%; filter: blur(2px); pointer-events: none;
}
.login-wrap::before {
  width: 380px; height: 380px; left: -140px; bottom: -150px;
  background: radial-gradient(circle at 35% 35%, rgba(63, 124, 255, 0.16), rgba(63, 124, 255, 0) 70%);
}
.login-wrap::after {
  width: 300px; height: 300px; right: -110px; top: -120px;
  background: radial-gradient(circle at 60% 40%, rgba(139, 124, 246, 0.18), rgba(139, 124, 246, 0) 70%);
}
.login-card {
  position: relative; z-index: 1;
  width: 436px; max-width: 100%; background: #fff;
  border: 1px solid var(--cb-border); border-radius: 22px; padding: 30px 30px 26px;
  box-shadow: 0 24px 60px rgba(23, 45, 92, 0.12);
}
.login-brand { display: flex; gap: 13px; align-items: center; margin-bottom: 24px; }
.mark {
  width: 44px; height: 44px; border-radius: 13px; flex: 0 0 44px;
  background: linear-gradient(135deg, #4b86ff 0%, #6f5cf0 100%);
  color: #fff; display: flex; align-items: center; justify-content: center;
  font-weight: 700; font-size: 15px; box-shadow: 0 8px 18px rgba(79, 118, 255, 0.32);
}
.login-brand h1 { font-size: 17px; margin: 0 0 4px; letter-spacing: -0.2px; }
.login-brand p { font-size: 11.5px; color: var(--cb-text-muted); margin: 0; }
.submit { width: 100%; margin-top: 6px; height: 40px; font-size: 14px; border-radius: 12px; }
.accounts { margin-top: 22px; border-top: 1px solid var(--cb-border); padding-top: 16px; }
.accounts-title { font-size: 11.5px; color: var(--cb-text-muted); margin-bottom: 9px; }
.account-list { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }
.account {
  text-align: left; border: 1px solid var(--cb-border); background: var(--cb-surface-soft);
  border-radius: 11px; padding: 8px 11px; cursor: pointer; font-size: 11px;
  color: var(--cb-text-secondary); display: flex; flex-direction: column; gap: 2px;
  font-family: inherit; transition: all 0.15s ease;
}
.account:hover { border-color: #cbdcff; background: var(--cb-primary-soft); color: var(--cb-primary); }
.account strong { font-size: 12px; color: var(--cb-text); font-weight: 600; }
.account:hover strong { color: var(--cb-primary); }
.notice { font-size: 11px; color: var(--cb-text-muted); margin: 16px 0 0; line-height: 1.65; }
:deep(.el-form-item__label) { font-size: 12px; color: var(--cb-text-secondary); padding-bottom: 4px; }
:deep(.el-form-item) { margin-bottom: 16px; }
</style>
