<template>
  <div class="cb-page">
    <PageHeader
      title="菜单与按钮权限"
      description="按「一级菜单 → 二级页面 → 三级按钮」查看权限树。角色权限页可直接勾选并保存；页面访问权限与按钮操作权限分别生效。"
    >
      <template #actions>
        <el-input v-model="keyword" placeholder="搜索菜单、页面或按钮" clearable style="width: 240px">
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <el-button type="primary" @click="$router.push('/system/permissions')">
          <el-icon><Key /></el-icon><span style="margin-left: 5px">按角色配置</span>
        </el-button>
      </template>
    </PageHeader>

    <div class="cb-grid cols-4 kpi-row">
      <StatTile icon="Menu" label="一级菜单" :value="MENU_GROUPS.length" sub="功能模块" />
      <StatTile icon="Files" label="二级页面" :value="MENU_ITEM_COUNT" sub="可单独配置页面访问" />
      <StatTile icon="Mouse" label="三级按钮权限" :value="buttonCount" sub="可单独配置操作按钮" />
      <StatTile icon="View" label="当前可访问页面" :value="visiblePageCount" :sub="`共 ${MENU_ITEM_COUNT} 个页面`" />
    </div>

    <div class="cb-hint info tree-hint">
      页面访问权使用独立菜单权限码；勾选页面时，系统会一并配置该页面所需的 API 查看权限。三级按钮会映射到后端操作权限，接口仍会进行服务端校验。
    </div>

    <section v-for="group in filteredGroups" :key="group.name" class="cb-card menu-group">
      <div class="cb-card-head">
        <div class="group-title-wrap">
          <el-tag size="small" effect="dark" type="primary">一级菜单</el-tag>
          <h3 class="cb-card-title">{{ group.name }}</h3>
        </div>
        <span class="cb-muted">{{ group.items.length }} 个二级页面</span>
      </div>
      <div class="cb-card-body pages">
        <article v-for="item in group.items" :key="item.path" class="page-row">
          <div class="page-head">
            <span class="page-level">二级页面</span>
            <span class="menu-icon"><el-icon><component :is="item.icon" /></el-icon></span>
            <div class="page-copy">
              <div class="page-title">{{ item.title }}</div>
              <div class="page-path cb-mono">{{ item.path }}</div>
            </div>
            <el-tag size="small" effect="light" :type="allowed(item) ? 'success' : 'info'">
              {{ allowed(item) ? '当前可访问' : '当前不可访问' }}
            </el-tag>
            <el-button size="small" text type="primary" :disabled="!allowed(item)" @click="go(item.path)">打开</el-button>
          </div>
          <div class="page-access">
            <span class="leaf-level">页面访问</span>
            <span class="cb-mono code">{{ item.menuPermission || '登录可见' }}</span>
            <span v-if="item.perm" class="api-map">API：<span class="cb-mono">{{ item.perm }}</span></span>
          </div>
          <div v-if="item.actions.length" class="button-list">
            <div v-for="action in filteredActions(item)" :key="action.key" class="button-leaf">
              <span class="leaf-level">三级按钮</span>
              <span class="button-label"><el-icon><Pointer /></el-icon>{{ action.label }}</span>
              <span class="cb-mono code">{{ buttonPermissionCode(item.path, action.key) }}</span>
              <span class="api-map">API：<span class="cb-mono">{{ action.apiPermission }}</span></span>
              <el-tag size="small" effect="light" :type="buttonAllowed(item, action) ? 'success' : 'info'">
                {{ buttonAllowed(item, action) ? '有权' : '无权' }}
              </el-tag>
            </div>
            <div v-if="!filteredActions(item).length && kw" class="cb-muted action-empty">没有匹配的按钮</div>
          </div>
          <div v-else class="no-action cb-muted">该页面没有单独登记的按钮权限</div>
        </article>
      </div>
    </section>
    <EmptyState v-if="!filteredGroups.length" title="没有匹配项" description="试试菜单名称、页面路由或按钮名称" />
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import EmptyState from '@/components/EmptyState.vue'
import { MENU_GROUPS, MENU_ITEM_COUNT, buttonPermissionCode, type MenuAction, type MenuItem } from '@/router/menu'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const router = useRouter()
const keyword = ref('')
const kw = computed(() => keyword.value.trim().toLowerCase())
const allItems = computed(() => MENU_GROUPS.flatMap((group) => group.items))
const buttonCount = computed(() => allItems.value.reduce((total, item) => total + item.actions.length, 0))
const visiblePageCount = computed(() => allItems.value.filter(allowed).length)

function allowed(item: MenuItem) {
  return (!item.menuPermission || auth.has(item.menuPermission)) && (!item.perm || auth.has(item.perm))
}
function buttonAllowed(item: MenuItem, action: MenuAction) {
  return auth.has(buttonPermissionCode(item.path, action.key))
}
function hit(text: string) {
  return !kw.value || text.toLowerCase().includes(kw.value)
}
const filteredActions = (item: MenuItem) => item.actions.filter((action) => hit(`${action.label} ${action.apiPermission} ${buttonPermissionCode(item.path, action.key)}`))
const filteredGroups = computed(() => MENU_GROUPS.map((group) => ({
  ...group,
  items: group.items.filter((item) => hit(`${group.name} ${item.title} ${item.path} ${item.perm || ''} ${item.menuPermission || ''}`) ||
    item.actions.some((action) => hit(`${action.label} ${action.apiPermission} ${buttonPermissionCode(item.path, action.key)}`)))
})).filter((group) => group.items.length))
function go(path: string) { router.push(path) }
</script>

<style scoped>
.kpi-row { margin-bottom: 14px; }
.tree-hint { margin-bottom: 14px; }
.menu-group { margin-bottom: 14px; }
.group-title-wrap { display: flex; align-items: center; gap: 10px; }
.group-title-wrap .cb-card-title { margin: 0; }
.pages { display: flex; flex-direction: column; gap: 10px; }
.page-row { border: 1px solid var(--cb-border); border-radius: var(--cb-radius-md); background: var(--cb-surface-soft); overflow: hidden; }
.page-head { display: flex; align-items: center; gap: 10px; padding: 10px 12px; }
.page-level, .leaf-level { flex: 0 0 auto; color: var(--cb-text-muted); font-size: 10px; font-weight: 700; text-transform: uppercase; }
.page-level { width: 70px; }
.menu-icon { width: 28px; height: 28px; flex: 0 0 28px; display: grid; place-items: center; border-radius: 8px; color: var(--cb-primary); background: var(--cb-primary-soft); }
.page-copy { flex: 1; min-width: 0; }
.page-title { font-size: 12.5px; font-weight: 650; }
.page-path { color: var(--cb-text-muted); font-size: 10.5px; margin-top: 2px; }
.page-access, .button-leaf { min-height: 34px; display: flex; align-items: center; gap: 10px; padding: 6px 12px 6px 92px; border-top: 1px solid var(--cb-border); background: #fff; }
.page-access .leaf-level, .button-leaf .leaf-level { width: 70px; }
.code { color: var(--cb-text-secondary); font-size: 10.5px; overflow-wrap: anywhere; }
.api-map { color: var(--cb-text-muted); font-size: 10.5px; margin-left: auto; }
.button-list { border-top: 1px solid var(--cb-border); }
.button-leaf { padding-left: 112px; }
.button-label { display: flex; align-items: center; gap: 5px; min-width: 165px; font-size: 11.5px; }
.button-leaf .el-tag { margin-left: 4px; }
.no-action, .action-empty { padding: 9px 14px 9px 92px; border-top: 1px solid var(--cb-border); background: #fff; font-size: 11px; }
@media (max-width: 900px) {
  .page-head, .page-access, .button-leaf { align-items: flex-start; flex-wrap: wrap; }
  .page-access, .button-leaf { padding-left: 14px; }
  .api-map { margin-left: 0; }
}
</style>
