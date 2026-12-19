<template>
  <div class="cb-page">
    <PageHeader
      title="角色权限"
      description="角色权限采用三级结构：一级菜单、二级页面、三级按钮；操作权限与后端 API 权限映射，角色调整后即时生效。"
    >
      <template #actions>
        <el-button @click="load" :loading="loading"><el-icon><Refresh /></el-icon><span style="margin-left: 5px">刷新</span></el-button>
        <el-button type="primary" @click="$router.push('/system/permissions')">
          <el-icon><Key /></el-icon><span style="margin-left: 5px">去分配权限</span>
        </el-button>
      </template>
    </PageHeader>

    <div class="cb-grid cols-4 kpi-row">
      <StatTile icon="UserFilled" label="角色数" :value="roles.length" sub="本组织已定义角色" />
      <StatTile icon="Key" label="权限码总数" :value="permissions.length" sub="由 seed 初始化，可在「权限分配」调整" />
      <StatTile icon="User" label="已授权用户" :value="assignedUsers" :sub="`共 ${userTotal} 个用户`" />
      <StatTile icon="Lock" label="固定角色" :value="1" sub="超级管理员权限不可调整" />
    </div>

    <div class="role-layout">
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">角色列表</h3></div>
        <div class="cb-card-body tight">
          <div v-for="r in roles" :key="r.code" class="role-item" :class="{ active: current?.code === r.code }" @click="current = r">
            <div class="role-item-main">
              <div class="role-name">{{ r.name }}</div>
              <div class="cb-mono role-code">{{ r.code }}</div>
            </div>
            <div class="role-item-meta">
              <el-tag size="small" effect="light" type="info">{{ r.permissions.length }} 权限</el-tag>
              <span class="cb-muted member">{{ memberCount(r.code) }} 人</span>
            </div>
          </div>
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head">
          <h3 class="cb-card-title">{{ current ? `${current.name} 的权限` : '权限' }}</h3>
          <div class="cb-card-extra">
            <el-tag v-if="current" size="small" effect="light">{{ current.permissions.length }} 项</el-tag>
            <el-button size="small" text type="primary" @click="$router.push('/system/permissions')">编辑</el-button>
          </div>
        </div>
        <div class="cb-card-body">
          <template v-if="current">
            <div v-for="(group, resource) in grouped" :key="resource" class="perm-group">
              <div class="perm-group-title">{{ resourceLabel(resource as string) }}</div>
              <div class="perm-tags">
                <el-tag v-for="p in group" :key="p.code" size="small" type="info" effect="light">{{ p.code }}</el-tag>
              </div>
            </div>
            <EmptyState v-if="!Object.keys(grouped).length" title="该角色暂无权限" description="前往「权限分配」为其勾选权限码" />
          </template>
          <EmptyState v-else title="请选择角色" description="左侧选择角色查看已配置权限" />
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import EmptyState from '@/components/EmptyState.vue'
import { systemApi } from '@/api'

const roles = ref<any[]>([])
const permissions = ref<any[]>([])
const users = ref<any[]>([])
const loading = ref(false)
const current = ref<any>(null)

const userTotal = computed(() => users.value.length)
const assignedUsers = computed(() => users.value.filter((u) => (u.roles || []).length).length)

const grouped = computed(() => {
  const out: Record<string, any[]> = {}
  for (const p of permissions.value) {
    if (!current.value?.permissions.includes(p.code)) continue
    const key = p.resource || 'other'
    if (!out[key]) out[key] = []
    out[key].push(p)
  }
  return out
})

const resourceLabel = (k: string) =>
  ({ system: '系统', dashboard: '驾驶舱', bi: '智能问数', product: '商品', order: '订单', inventory: '库存',
     cs: '客服', agent: 'Agent 使用', selection: '选品', forecast: '预测', replenishment: '补货', content: '内容',
     task: '任务', file: '文件', storage: '对象存储' } as any)[k] || k

function memberCount(code: string) {
  return users.value.filter((u) => (u.roles || []).includes(code)).length
}

async function load() {
  loading.value = true
  try {
    const [r, p, u] = await Promise.all([
      systemApi.roles(),
      systemApi.permissions(),
      systemApi.users({ page: 1, page_size: 100 }).catch(() => ({ items: [] } as any))
    ])
    roles.value = r || []
    permissions.value = p || []
    users.value = (u as any)?.items || []
    const keep = current.value?.code
    current.value = roles.value.find((x) => x.code === keep) || roles.value[0] || null
  } finally {
    loading.value = false
  }
}
onMounted(load)
</script>

<style scoped>
.kpi-row { margin-bottom: 16px; }
.role-layout { display: grid; grid-template-columns: 320px minmax(0, 1fr); gap: 16px; align-items: start; }
.role-item {
  display: flex; justify-content: space-between; align-items: center; gap: 8px;
  padding: 10px 16px; cursor: pointer; border-left: 3px solid transparent;
  transition: background 0.14s ease;
}
.role-item:hover { background: var(--cb-surface-soft); }
.role-item.active { background: var(--cb-primary-soft); border-left-color: var(--cb-primary); }
.role-item-main { min-width: 0; }
.role-name { font-size: 12.5px; font-weight: 600; }
.role-code { font-size: 10.5px; color: var(--cb-text-muted); }
.role-item-meta { display: flex; align-items: center; gap: 8px; flex: 0 0 auto; }
.member { font-size: 11.5px; }
.perm-group { margin-bottom: 14px; }
.perm-group-title { font-size: 11.5px; color: var(--cb-text-muted); margin-bottom: 6px; font-weight: 600; }
.perm-tags { display: flex; flex-wrap: wrap; gap: 5px; }
@media (max-width: 900px) { .role-layout { grid-template-columns: 1fr; } }
</style>
