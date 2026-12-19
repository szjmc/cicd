<template>
  <div class="layout">
    <aside class="sidebar" :class="{ collapsed }">
      <div class="brand" @click="$router.push('/')">
        <div class="brand-mark">
          <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
            <rect x="2.5" y="3.5" width="8" height="8" rx="2.4" fill="#fff" opacity="0.95" />
            <rect x="13" y="3.5" width="8" height="8" rx="2.4" fill="#fff" opacity="0.7" />
            <rect x="2.5" y="13" width="8" height="8" rx="2.4" fill="#fff" opacity="0.7" />
            <rect x="13" y="13" width="8" height="8" rx="2.4" fill="#fff" opacity="0.95" />
          </svg>
        </div>
        <div v-if="!collapsed" class="brand-text">
          <div class="brand-name">CrossBorder AI Hub</div>
          <div class="brand-sub">AI 跨境电商中枢</div>
        </div>
      </div>

      <el-scrollbar class="nav-scroll">
        <nav class="nav">
          <template v-for="group in menuGroups" :key="group.name">
            <div v-if="group.items.length" class="nav-group">
              <button v-if="!collapsed" type="button" class="nav-group-title" :aria-expanded="!closedGroups[group.name]" @click="toggleGroup(group.name)"><span>{{ group.name }}</span><span>{{ closedGroups[group.name] ? '▸' : '▾' }}</span></button>
              <div v-else class="nav-group-line" />
              <router-link
                v-for="item in (collapsed || !closedGroups[group.name] ? group.items : [])"
                :key="item.path"
                :to="item.path"
                class="nav-item"
                :class="{ active: isActive(item.path) }"
                :title="item.title"
              >
                <el-icon class="nav-icon"><component :is="item.icon" /></el-icon>
                <span v-if="!collapsed" class="nav-label">{{ item.title }}</span>
              </router-link>
            </div>
          </template>
        </nav>
      </el-scrollbar>

      <div class="nav-foot">
        <router-link class="nav-item" to="/profile">
          <el-icon class="nav-icon"><User /></el-icon>
          <span v-if="!collapsed" class="nav-label">个人中心</span>
        </router-link>
      </div>
    </aside>

    <div class="main">
      <header class="topbar">
        <div class="topbar-left">
          <button class="icon-btn" @click="app.toggleSidebar()" :title="collapsed ? '展开菜单' : '收起菜单'">
            <el-icon :size="16"><Fold v-if="!collapsed" /><Expand v-else /></el-icon>
          </button>
          <div class="crumb">
            <span class="crumb-group">{{ currentGroup }}</span>
            <el-icon class="crumb-sep"><ArrowRight /></el-icon>
            <span class="crumb-title">{{ currentTitle }}</span>
          </div>
        </div>
        <div class="topbar-right">
          <el-tooltip :content="statusText" placement="bottom">
            <span class="status-chip" :class="statusTone">
              <i class="dot" />{{ statusShort }}
            </span>
          </el-tooltip>
          <el-dropdown trigger="click" @command="onUserCommand">
            <span class="user-chip">
              <span class="avatar">{{ initials }}</span>
              <span class="user-meta">
                <span class="user-name">{{ auth.displayName }}</span>
                <span class="user-role">{{ roleLabel }}</span>
              </span>
              <el-icon class="user-caret"><CaretBottom /></el-icon>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item disabled>组织 ID：{{ auth.user?.org_id }}</el-dropdown-item>
                <el-dropdown-item disabled>角色：{{ (auth.user?.roles || []).join(', ') }}</el-dropdown-item>
                <el-dropdown-item divided command="profile">个人中心</el-dropdown-item>
                <el-dropdown-item command="password">修改密码</el-dropdown-item>
                <el-dropdown-item command="logout">退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <main class="content">
        <router-view v-slot="{ Component }">
          <component :is="Component" />
        </router-view>
      </main>
    </div>

    <el-dialog v-model="pwdVisible" title="修改密码" width="420px">
      <el-form label-width="88px">
        <el-form-item label="原密码"><el-input v-model="pwdForm.old" type="password" show-password /></el-form-item>
        <el-form-item label="新密码"><el-input v-model="pwdForm.new" type="password" show-password /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="pwdVisible = false">取消</el-button>
        <el-button type="primary" @click="changePassword">确认</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { useAppStore } from '@/stores/app'
import { authApi } from '@/api'
import { MENU_GROUPS, MENU_PATHS } from '@/router/menu'

const auth = useAuthStore()
const app = useAppStore()
const route = useRoute()
const router = useRouter()

const collapsed = computed(() => app.sidebarCollapsed)
const closedGroups = ref<Record<string, boolean>>({})
function toggleGroup(name: string) { closedGroups.value = { ...closedGroups.value, [name]: !closedGroups.value[name] } }

const menuGroups = computed(() =>
  MENU_GROUPS.map((g) => ({
    name: g.name,
    items: g.items.filter((i) =>
      (!i.menuPermission || auth.has(i.menuPermission)) && (!i.perm || auth.has(i.perm))
    )
  }))
)

const currentTitle = computed(() => (route.meta.title as string) || '')
const currentGroup = computed(() => (route.meta.group as string) || '工作台')
// 最长前缀优先：/replenishment 不会抢占 /replenishment/planner 的高亮
const ALL_PATHS = MENU_PATHS
const isActive = (path: string) => {
  if (path === '/') return route.path === '/'
  if (route.path === path) return true
  if (!route.path.startsWith(path + '/')) return false
  const better = ALL_PATHS.some(
    (p) => p !== path && p.length > path.length && route.path.startsWith(p)
  )
  return !better
}
const initials = computed(() => (auth.displayName || 'U').slice(0, 1).toUpperCase())
const roleLabel = computed(() => {
  const map: Record<string, string> = {
    SUPER_ADMIN: '超级管理员',
    ORG_ADMIN: '组织管理员',
    OPERATOR: '运营人员',
    CUSTOMER_SERVICE: '客服人员',
    DATA_ANALYST: '数据分析',
    PURCHASER: '采购人员',
    VIEWER: '只读人员'
  }
  const first = (auth.user?.roles || [])[0]
  return first ? map[first] || first : '未分配角色'
})

const statusShort = computed(() => {
  const s = app.serviceStatus
  if (!s) return '服务状态未知'
  if (s.llm?.is_mock) return 'MOCK 适配器'
  return 'AI 已连接'
})
const statusTone = computed(() => (app.serviceStatus?.llm?.is_mock ? 'warn' : 'ok'))
const statusText = computed(() => {
  const s = app.serviceStatus
  if (!s) return '无法获取服务状态'
  return `LLM: ${s.llm?.provider} (${s.llm?.model}) | 向量库: ${s.vector_store?.provider} | ComfyUI: ${s.comfyui?.is_configured ? '已配置' : '未配置'}`
})

const pwdVisible = ref(false)
const pwdForm = ref({ old: '', new: '' })

async function onUserCommand(cmd: string) {
  if (cmd === 'profile') router.push('/profile')
  if (cmd === 'logout') {
    await auth.logout()
    router.push('/login')
  }
  if (cmd === 'password') {
    pwdForm.value = { old: '', new: '' }
    pwdVisible.value = true
  }
}

async function changePassword() {
  if (pwdForm.value.new.length < 8) {
    ElMessage.warning('新密码至少 8 位')
    return
  }
  await authApi.changePassword(pwdForm.value.old, pwdForm.value.new)
  ElMessage.success('密码已修改')
  pwdVisible.value = false
}

onMounted(() => {
  app.loadStatus()
})
</script>

<style scoped>
.layout { display: flex; height: 100vh; overflow: hidden; background: var(--cb-bg); }

/* 白色窄侧栏（参考图） */
.sidebar {
  width: 214px; flex: 0 0 214px; background: #fff;
  border-right: 1px solid var(--cb-border);
  display: flex; flex-direction: column;
  transition: width 0.18s ease, flex-basis 0.18s ease;
}
.sidebar.collapsed { width: 72px; flex-basis: 72px; }

.brand { display: flex; align-items: center; gap: 10px; padding: 16px 16px 14px; cursor: pointer; }
.brand-mark {
  width: 34px; height: 34px; border-radius: 11px; flex: 0 0 34px;
  background: linear-gradient(135deg, #4b86ff 0%, #6f5cf0 100%);
  display: flex; align-items: center; justify-content: center;
  box-shadow: 0 6px 14px rgba(79, 118, 255, 0.32);
}
.brand-text { min-width: 0; }
.brand-name { font-size: 12.5px; color: var(--cb-text); font-weight: 700; letter-spacing: -0.2px; white-space: nowrap; }
.brand-sub { font-size: 10.5px; color: var(--cb-text-muted); margin-top: 1px; }

.nav-scroll { flex: 1; }
.nav { padding: 4px 10px 16px; }
.nav-group { margin-bottom: 4px; }
.nav-group-title {
  font-size: 10.5px; color: #a3b1c6; letter-spacing: 0.4px; font-weight: 600;
  padding: 12px 10px 6px; width: 100%; display: flex; justify-content: space-between;
  background: transparent; border: 0; text-align: left; cursor: pointer;
}
.nav-group-line { height: 1px; background: var(--cb-border); margin: 8px 8px; }

.nav-item {
  position: relative; display: flex; align-items: center; gap: 10px;
  padding: 8px 10px; border-radius: 10px; color: var(--cb-text-secondary);
  font-size: 12.5px; white-space: nowrap; margin-bottom: 2px;
  transition: background 0.14s ease, color 0.14s ease;
}
.nav-item:hover { background: var(--cb-primary-soft-2); color: var(--cb-primary); }
.nav-item.active { background: var(--cb-primary-soft); color: var(--cb-primary); font-weight: 600; }
.nav-icon { font-size: 15px; flex: 0 0 15px; }
.sidebar.collapsed .nav-item { justify-content: center; padding: 9px 0; }

.nav-foot { border-top: 1px solid var(--cb-border); padding: 8px 10px 12px; }

/* 主体 */
.main { flex: 1; display: flex; flex-direction: column; min-width: 0; }
.topbar {
  height: 58px; flex: 0 0 58px; background: transparent;
  display: flex; align-items: center; justify-content: space-between; padding: 0 24px 0 14px;
}
.topbar-left { display: flex; align-items: center; gap: 12px; min-width: 0; }
.icon-btn {
  width: 30px; height: 30px; border-radius: 9px; border: 1px solid var(--cb-border);
  background: #fff; color: var(--cb-text-secondary); display: flex; align-items: center;
  justify-content: center; cursor: pointer; transition: all 0.15s ease;
}
.icon-btn:hover { color: var(--cb-primary); border-color: #cbdcff; background: var(--cb-primary-soft-2); }
.crumb { display: flex; align-items: center; gap: 7px; font-size: 12.5px; min-width: 0; }
.crumb-group { color: var(--cb-text-muted); }
.crumb-sep { font-size: 10px; color: #c3d0e4; }
.crumb-title { color: var(--cb-text); font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.topbar-right { display: flex; align-items: center; gap: 12px; }
.status-chip {
  display: inline-flex; align-items: center; gap: 6px; font-size: 11.5px; font-weight: 550;
  border-radius: 20px; padding: 5px 11px; color: var(--cb-success); background: var(--cb-success-soft);
}
.status-chip .dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
.status-chip.warn { color: var(--cb-warning); background: var(--cb-warning-soft); }

.user-chip {
  display: inline-flex; align-items: center; gap: 9px; cursor: pointer;
  background: #fff; border: 1px solid var(--cb-border); border-radius: 22px;
  padding: 4px 12px 4px 5px; transition: box-shadow 0.15s ease;
}
.user-chip:hover { box-shadow: var(--cb-shadow-md); }
.avatar {
  width: 27px; height: 27px; border-radius: 50%; flex: 0 0 27px;
  background: linear-gradient(135deg, #4b86ff, #6f5cf0); color: #fff;
  display: flex; align-items: center; justify-content: center; font-size: 12px; font-weight: 650;
}
.user-meta { display: flex; flex-direction: column; line-height: 1.2; }
.user-name { font-size: 12.5px; color: var(--cb-text); font-weight: 600; }
.user-role { font-size: 10.5px; color: var(--cb-text-muted); }
.user-caret { font-size: 11px; color: var(--cb-text-muted); }

.content { flex: 1; overflow: auto; }

@media (max-width: 1100px) {
  .sidebar { width: 72px; flex-basis: 72px; }
  .nav-label, .brand-text, .nav-group-title, .user-meta { display: none; }
  .nav-item { justify-content: center; padding: 9px 0; }
}
</style>
