<template>
  <div class="cb-page">
    <PageHeader
      title="角色权限分配"
      description="按角色配置权限：一级菜单控制模块，二级页面控制入口，三级按钮控制具体操作；保存后后端会同步展开对应的 API 权限。"
    >
      <template #actions>
        <el-input v-model="keyword" clearable placeholder="搜索菜单、页面或权限" style="width: 220px">
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <el-button @click="load" :loading="loading"><el-icon><Refresh /></el-icon><span style="margin-left: 5px">刷新</span></el-button>
        <el-button v-permission="buttonPermissionCode('/system/permissions', 'assign-role-permissions')" type="primary" :disabled="!editable || !dirty" :loading="saving" @click="save">保存变更</el-button>
      </template>
    </PageHeader>

    <div class="cb-grid cols-4 kpi-row">
      <StatTile icon="Menu" label="一级菜单" :value="MENU_GROUPS.length" sub="模块权限" />
      <StatTile icon="Files" label="二级页面" :value="MENU_ITEM_COUNT" sub="页面可单独授权" />
      <StatTile icon="Mouse" label="三级按钮" :value="buttonCount" sub="操作可单独授权" />
      <StatTile icon="Select" label="当前选中权限" :value="picked.length" :sub="dirty ? '存在未保存变更' : '与当前角色配置一致'" :tone="dirty ? 'warning' : 'success'" />
    </div>

    <div class="cb-hint info tree-hint">
      勾选一级或二级节点会级联选择其下级；取消单个三级按钮不会影响同页其他按钮。页面访问与按钮权限都会由后端校验，不只是隐藏菜单。
    </div>

    <div class="permission-layout">
      <section class="cb-card role-card">
        <div class="cb-card-head">
          <h3 class="cb-card-title">角色</h3>
          <span class="cb-muted">{{ roles.length }} 个</span>
        </div>
        <div class="cb-card-body role-list">
          <button
            v-for="role in roles"
            :key="role.code"
            type="button"
            class="role-row"
            :class="{ active: currentRole?.code === role.code }"
            @click="pick(role)"
          >
            <span class="role-main">
              <strong>{{ role.name }}</strong>
              <small class="cb-mono">{{ role.code }}</small>
            </span>
            <el-tag size="small" effect="light" type="info">{{ role.permissions.length }}</el-tag>
          </button>
          <EmptyState v-if="!roles.length && !loading" title="暂无角色" description="请先初始化角色数据" />
        </div>
      </section>

      <section class="cb-card tree-card">
        <div class="cb-card-head">
          <div>
            <h3 class="cb-card-title">{{ currentRole ? `${currentRole.name} · 权限树` : '权限树' }}</h3>
            <span class="cb-muted level-caption">一级菜单 / 二级页面 / 三级按钮</span>
          </div>
          <div class="cb-card-extra">
            <el-tag v-if="dirty" size="small" type="warning" effect="light">未保存</el-tag>
            <el-tag v-if="currentRole?.code === 'SUPER_ADMIN'" size="small" type="info" effect="light">系统固定</el-tag>
          </div>
        </div>
        <div class="cb-card-body tree-body">
          <div v-if="!currentRole" class="cb-empty">请选择左侧角色</div>
          <template v-else>
            <div v-if="!editable" class="cb-hint" style="margin-bottom: 12px">
              超级管理员权限固定且不可调整；普通角色不能获得平台级 <span class="cb-mono">system:admin</span> 权限。
            </div>
            <el-tree
              :key="`${treeKey}:${keyword}`"
              ref="treeRef"
              :data="treeData"
              :props="treeProps"
              node-key="id"
              show-checkbox
              default-expand-all
              :expand-on-click-node="true"
              :check-on-click-node="false"
              :default-checked-keys="checkedKeys"
              @check="onTreeCheck"
            >
              <template #default="{ data }">
                <div class="tree-node" :class="`level-${data.level}`">
                  <span class="level-badge" :class="`badge-${data.level}`">{{ levelLabel(data) }}</span>
                  <span v-if="data.icon" class="node-icon"><el-icon><component :is="data.icon" /></el-icon></span>
                  <span class="node-label">{{ data.label }}</span>
                  <span v-if="data.path" class="node-path cb-mono">{{ data.path }}</span>
                  <span v-if="data.apiPermission" class="node-api">API · {{ data.apiPermission }}</span>
                  <el-tag v-if="data.fixed" size="small" type="warning" effect="light">保留</el-tag>
                  <el-tag v-if="data.permissionCode && data.kind === 'page-access'" size="small" effect="plain" type="info">页面访问</el-tag>
                  <span v-if="data.kind === 'action'" class="action-mark">按钮</span>
                </div>
              </template>
            </el-tree>
          </template>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import EmptyState from '@/components/EmptyState.vue'
import { systemApi } from '@/api'
import {
  MENU_GROUPS, MENU_ITEM_COUNT, buttonPermissionCode, menuPermissionCode,
  type MenuAction, type MenuItem
} from '@/router/menu'

interface PermissionNode {
  id: string
  label: string
  level: 1 | 2 | 3
  kind: 'group' | 'page' | 'page-access' | 'action' | 'extra'
  permissionCodes: string[]
  children?: PermissionNode[]
  path?: string
  icon?: string
  apiPermission?: string
  permissionCode?: string
  fixed?: boolean
  disabled?: boolean
}

const treeProps = { label: 'label', children: 'children', disabled: 'disabled' }
const RESOURCE_LABEL: Record<string, string> = {
  system: '系统管理', dashboard: '驾驶舱', bi: '智能问数', product: '商品', order: '订单',
  inventory: '库存', cs: '智能客服', agent: 'Agent', selection: '选品', forecast: '销量预测',
  replenishment: '智能补货', content: '内容创作', task: '任务中心', file: '文件', storage: '对象存储',
  risk: '风险管理', customs: '关税', procurement: '采购报价', finance: '财务', cost: '成本', datahub: '全球数据中心'
}

const loading = ref(false)
const saving = ref(false)
const keyword = ref('')
const roles = ref<any[]>([])
const permissions = ref<any[]>([])
const currentRole = ref<any>(null)
const picked = ref<string[]>([])
const treeRef = ref<any>(null)
const treeKey = ref(0)
const editable = computed(() => !!currentRole.value && currentRole.value.code !== 'SUPER_ADMIN')
const buttonCount = computed(() => MENU_GROUPS.reduce((n, group) => n + group.items.reduce((m, item) => m + item.actions.length, 0), 0))

const permissionByCode = computed(() => new Map(permissions.value.map((p) => [p.code, p])))
const fullTreeData = computed<PermissionNode[]>(() => {
  const roots: PermissionNode[] = MENU_GROUPS.map((group, groupIndex) => ({
    id: `group:${groupIndex}:${group.name}`,
    label: group.name,
    level: 1,
    kind: 'group',
    permissionCodes: [],
    children: group.items.map((item) => pageNode(item))
  }))

  const mappedLegacy = new Set<string>()
  for (const group of MENU_GROUPS) for (const item of group.items) {
    if (item.perm) mappedLegacy.add(item.perm)
    for (const action of item.actions) mappedLegacy.add(action.apiPermission)
  }
  const allUiCodes = new Set<string>()
  for (const group of MENU_GROUPS) for (const item of group.items) {
    const menuCode = menuPermissionCode(item.path)
    if (menuCode) allUiCodes.add(menuCode)
    for (const action of item.actions) allUiCodes.add(buttonPermissionCode(item.path, action.key))
  }
  const extraPermissions = permissions.value.filter((permission) =>
    !mappedLegacy.has(permission.code) && !allUiCodes.has(permission.code)
  )
  if (extraPermissions.length) {
    roots.push({
      id: 'group:extra', label: '系统级能力', level: 1, kind: 'group', permissionCodes: [],
      children: [{
        id: 'page:extra', label: '其他功能权限', level: 2, kind: 'page', permissionCodes: [],
        children: extraPermissions.map((permission) => ({
          id: `extra:${permission.code}`,
          label: permission.name || permission.code,
          level: 3 as const,
          kind: 'extra' as const,
          permissionCodes: [permission.code],
          apiPermission: permission.code,
          fixed: permission.code === 'system:admin',
          disabled: !editable.value || permission.code === 'system:admin'
        }))
      }]
    })
  }
  return roots
})
const treeData = computed(() => filterTree(fullTreeData.value, keyword.value.trim().toLowerCase()))

function pageNode(item: MenuItem): PermissionNode {
  const pageCode = menuPermissionCode(item.path)
  const leaves: PermissionNode[] = [{
    id: `page-access:${item.path}`,
    label: pageCode ? '页面访问' : '登录即可访问',
    level: 3,
    kind: 'page-access',
    permissionCodes: [...new Set([pageCode, item.perm].filter(Boolean) as string[])],
    permissionCode: pageCode,
    apiPermission: item.perm,
    disabled: !editable.value || !pageCode
  }]
  for (const action of item.actions) leaves.push(actionNode(item, action))
  return {
    id: `page:${item.path}`,
    label: item.title,
    level: 2,
    kind: 'page',
    permissionCodes: [],
    path: item.path,
    icon: item.icon,
    children: leaves,
    disabled: !editable.value
  }
}

function actionNode(item: MenuItem, action: MenuAction): PermissionNode {
  const code = buttonPermissionCode(item.path, action.key)
  const permissionName = permissionByCode.value.get(code)?.name
  return {
    id: `button:${item.path}:${action.key}`,
    label: permissionName || action.label,
    level: 3,
    kind: 'action',
    permissionCodes: [code, action.apiPermission],
    permissionCode: code,
    apiPermission: action.apiPermission,
    disabled: !editable.value
  }
}

function filterTree(nodes: PermissionNode[], query: string): PermissionNode[] {
  if (!query) return nodes
  return nodes.map((node) => {
    const selfMatches = `${node.label} ${node.path || ''} ${node.apiPermission || ''} ${node.permissionCode || ''}`.toLowerCase().includes(query)
    if (selfMatches) return { node, matches: true }
    const children = node.children ? filterTree(node.children, query) : []
    return { node: { ...node, ...(node.children ? { children } : {}) }, matches: children.length > 0 }
  }).filter((entry) => entry.matches).map((entry) => entry.node)
}

const checkedKeys = computed(() => leafNodes(fullTreeData.value)
  .filter((node) => nodeIsGranted(node, new Set(picked.value)))
  .map((node) => node.id))
const dirty = computed(() => {
  const current = [...(currentRole.value?.permissions || [])].sort().join(',')
  const next = [...picked.value].sort().join(',')
  return current !== next
})

function leafNodes(nodes: PermissionNode[]): PermissionNode[] {
  return nodes.flatMap((node) => node.children?.length ? leafNodes(node.children) : [node])
}
function nodeIsGranted(node: PermissionNode, codes: Set<string>) {
  const hasMenuAssignments = [...codes].some((code) => code.startsWith('menu:') || code.startsWith('button:'))
  if (node.permissionCode && hasMenuAssignments) return codes.has(node.permissionCode)
  return node.permissionCodes.some((code) => codes.has(code))
}
function levelLabel(node: PermissionNode) {
  if (node.level === 1) return '一级'
  if (node.level === 2) return '二级'
  return node.kind === 'page-access' ? '访问' : node.kind === 'extra' ? '权限' : '按钮'
}
function pick(role: any) {
  currentRole.value = role
  picked.value = [...(role.permissions || [])]
  treeKey.value += 1
}

function onTreeCheck() {
  if (!treeRef.value) return
  const visibleLeaves = leafNodes(treeData.value)
  const visibleIds = new Set(visibleLeaves.map((node) => node.id))
  const checked = treeRef.value.getCheckedNodes(true, false) as PermissionNode[]
  const visibleCodes = checked.flatMap((node) => node.permissionCodes || [])
  const currentCodes = new Set(picked.value)
  const hiddenCodes = leafNodes(fullTreeData.value)
    .filter((node) => !visibleIds.has(node.id) && nodeIsGranted(node, currentCodes))
    .flatMap((node) => node.permissionCodes || [])
  picked.value = [...new Set([...visibleCodes, ...hiddenCodes])].sort()
}

async function load() {
  loading.value = true
  try {
    const [roleRows, permissionRows] = await Promise.all([systemApi.roles(), systemApi.permissions()])
    roles.value = roleRows || []
    permissions.value = permissionRows || []
    const keep = currentRole.value?.code
    const next = roles.value.find((role) => role.code === keep) ||
      roles.value.find((role) => role.code === 'ORG_ADMIN') || roles.value[0]
    if (next) pick(next)
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.message || error?.message || '权限数据加载失败')
  } finally {
    loading.value = false
  }
}

async function save() {
  if (!currentRole.value || !editable.value) return
  saving.value = true
  try {
    await systemApi.setRolePermissions(currentRole.value.id, picked.value)
    ElMessage.success('权限已保存；对应 API 权限已同步更新')
    await load()
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.message || error?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.kpi-row { margin-bottom: 14px; }
.tree-hint { margin-bottom: 14px; }
.permission-layout { display: grid; grid-template-columns: 292px minmax(0, 1fr); gap: 14px; align-items: start; }
.role-card, .tree-card { min-width: 0; }
.role-list { display: flex; flex-direction: column; gap: 6px; max-height: calc(100vh - 300px); overflow: auto; }
.role-row { display: flex; width: 100%; justify-content: space-between; align-items: center; gap: 8px; padding: 9px 10px; border: 1px solid transparent; border-radius: var(--cb-radius-sm); background: var(--cb-surface-soft); text-align: left; cursor: pointer; }
.role-row:hover { border-color: #cbdcff; }
.role-row.active { border-color: #cbdcff; background: var(--cb-primary-soft); }
.role-main { display: flex; flex-direction: column; min-width: 0; }
.role-main strong { font-size: 12.5px; font-weight: 650; }
.role-main small { color: var(--cb-text-muted); font-size: 10.5px; }
.level-caption { display: block; margin-top: 3px; font-size: 10.5px; }
.tree-body { max-height: calc(100vh - 300px); overflow: auto; }
.tree-node { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; min-height: 26px; width: 100%; padding: 2px 4px; }
.level-badge { flex: 0 0 42px; text-align: center; border-radius: 10px; padding: 2px 4px; font-size: 9.5px; font-weight: 700; color: #526178; background: #eef2f8; }
.badge-1 { color: #3244a2; background: #e8ebff; }
.badge-2 { color: #006e78; background: #e0f6f5; }
.badge-3 { color: #935317; background: #fff2df; }
.node-icon { display: inline-flex; color: var(--cb-primary); }
.node-label { font-size: 12px; color: var(--cb-text-primary); }
.node-path { color: var(--cb-text-muted); font-size: 10px; }
.node-api { margin-left: auto; color: var(--cb-text-muted); font-size: 10px; }
.action-mark { color: #9a6419; background: #fff3df; border-radius: 8px; padding: 2px 6px; font-size: 9px; }
.tree-body :deep(.el-tree) { background: transparent; }
.tree-body :deep(.el-tree-node__content) { height: auto; min-height: 34px; border-radius: 6px; }
.tree-body :deep(.el-tree-node__content:hover) { background: var(--cb-surface-soft); }
.tree-body :deep(.el-tree-node__children) { border-left: 1px dashed var(--cb-border); margin-left: 8px; }
@media (max-width: 950px) { .permission-layout { grid-template-columns: 1fr; } .role-list, .tree-body { max-height: none; } }
</style>
