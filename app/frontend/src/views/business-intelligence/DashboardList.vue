<template>
  <div class="cb-page">
    <PageHeader title="驾驶舱" description="设计态与发布态分离：编辑草稿不会影响线上发布版；发布时保存布局快照；卡片数据每次打开按最新业务事实刷新。">
      <template #actions>
        <el-button v-permission="buttonPermissionCode('/dashboards', 'manage-dashboard')" type="primary" @click="createVisible = true">新建驾驶舱</el-button>
      </template>
    </PageHeader>

    <div v-if="!rows.length && !loading" class="cb-card"><EmptyState title="还没有驾驶舱" description="创建第一个经营驾驶舱，或先用自然语言描述你想要的看板">
      <el-button v-permission="buttonPermissionCode('/dashboards', 'manage-dashboard')" type="primary" @click="createVisible = true">新建驾驶舱</el-button></EmptyState></div>

    <div class="cb-grid cols-3">
      <div v-for="d in rows" :key="d.id" class="cb-card dash-card">
        <div class="dash-head">
          <div>
            <div class="dash-name">{{ d.name }}</div>
            <div class="cb-muted" style="font-size: 11.5px; margin-top: 3px">
              {{ d.description || '无描述' }}
            </div>
          </div>
          <StatusTag :status="d.status" :label="d.status === 'PUBLISHED' ? '已发布' : '草稿'" />
        </div>
        <div class="dash-meta">
          <span>版本 v{{ d.version }}</span>
          <span>·</span>
          <span>{{ cardCount(d) }} 张卡片</span>
        </div>
        <div class="dash-actions">
          <el-button v-permission="buttonPermissionCode('/dashboards', 'manage-dashboard')" size="small" @click="$router.push(`/dashboards/${d.id}/design`)">设计</el-button>
          <el-button size="small" type="primary" :disabled="d.status !== 'PUBLISHED'" @click="$router.push(`/dashboards/${d.id}/display`)">大屏</el-button>
        </div>
      </div>
    </div>

    <el-dialog v-model="createVisible" title="新建驾驶舱" width="480px">
      <el-form label-position="top">
        <el-form-item label="名称"><el-input v-model="form.name" placeholder="如：Q4 经营驾驶舱" /></el-form-item>
        <el-form-item label="描述"><el-input v-model="form.description" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/dashboards', 'manage-dashboard')" type="primary" :loading="creating" @click="create">创建并进入设计器</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import EmptyState from '@/components/EmptyState.vue'
import { dashboardApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const router = useRouter()
const rows = ref<any[]>([])
const loading = ref(false)
const createVisible = ref(false)
const creating = ref(false)
const form = ref({ name: '', description: '' })

function cardCount(d: any) {
  return d.published_layout?.cards?.length ?? d.layout?.cards?.length ?? 0
}

async function load() {
  loading.value = true
  try {
    rows.value = await dashboardApi.list()
  } finally {
    loading.value = false
  }
}

async function create() {
  if (!form.value.name) return ElMessage.warning('请填写名称')
  creating.value = true
  try {
    const d = await dashboardApi.create(form.value)
    ElMessage.success('已创建')
    createVisible.value = false
    router.push(`/dashboards/${d.id}/design`)
  } finally {
    creating.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.dash-card { padding: 14px 16px; display: flex; flex-direction: column; gap: 8px; }
.dash-head { display: flex; justify-content: space-between; gap: 10px; align-items: flex-start; }
.dash-name { font-size: 14px; font-weight: 600; }
.dash-meta { font-size: 11.5px; color: var(--cb-text-muted); display: flex; gap: 6px; }
.dash-actions { display: flex; gap: 8px; margin-top: 4px; }
</style>
