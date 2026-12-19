<template>
  <div class="cb-page">
    <PageHeader title="数据权限"
      description="数据集授权 + 租户隔离实测：企业内数据默认 PRIVATE，只有上传者、被显式授权的用户/租户/角色（或管理员）可见；跨租户一律不可见。业务模块读数据必须经统一数据服务，越权请求会被计数并拒绝。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/datahub/permissions、/datahub/access/*</el-tag>
        <el-tag size="small" type="danger">默认不跨租户</el-tag>
      </template>
      <template #actions>
        <el-button size="small" @click="load">刷新</el-button>
        <el-button v-permission="buttonPermissionCode('/data-hub/permission', 'grant-data-permission')" size="small" type="primary" @click="dlg = true">新增授权</el-button>
      </template>
    </PageHeader>

    <div class="grid">
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">租户隔离实测</h3>
          <span class="hint">当前租户 {{ iso.tenant_id }}</span></div>
        <div class="cb-card-body">
          <div class="iso">
            <div class="ibox"><b>{{ iso.visible }}</b><span>可见数据集</span></div>
            <div class="ibox danger"><b>{{ iso.hidden }}</b><span>不可见</span></div>
          </div>
          <el-table :data="iso.datasets || []" size="small" border>
            <el-table-column prop="code" label="数据集" width="170" />
            <el-table-column prop="access_scope" label="范围" width="100" />
            <el-table-column prop="tenant_id" label="租户" width="90" />
            <el-table-column label="我可见" width="90">
              <template #default="{ row }">
                <el-tag size="small" :type="row.visible ? 'success' : 'danger'">{{ row.visible ? '可见' : '拒绝' }}</el-tag>
              </template>
            </el-table-column>
          </el-table>
          <p class="note">{{ iso.rule }}</p>
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">业务侧调用校验</h3>
          <span class="hint">选品 / 研发 / Agent 唯一入口</span></div>
        <div class="cb-card-body">
          <div class="probe">
            <el-select v-model="probe.module" size="small" style="width: 180px">
              <el-option label="选品工作台" value="product_selection" />
              <el-option label="自研中心" value="rd_center" />
              <el-option label="Agent 运行时" value="agent_runtime" />
            </el-select>
            <el-input-number v-model="probe.min_quality" size="small" :min="0" :max="1" :step="0.1" />
            <el-checkbox v-model="probe.include_test_data" size="small">包含测试数据</el-checkbox>
            <el-button size="small" :loading="busy" @click="probeAccess">调用</el-button>
          </div>
          <div v-if="access" class="acc">
            <div class="kv"><span>可见记录</span><b>{{ access.total }}</b></div>
            <div class="kv"><span>因权限被拒</span><b>{{ access.blocked_by_permission }}</b></div>
            <div class="kv"><span>过滤掉的测试数据</span><b>{{ access.excluded_test_data }}</b></div>
            <div class="kv"><span>授权数据集</span><b>{{ access.authorized_datasets?.join(', ') || '—' }}</b></div>
            <div class="kv"><span>写入血缘调用痕迹</span><b>{{ access.lineage_touched }} 条</b></div>
          </div>
        </div>
      </section>
    </div>

    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">授权记录</h3></div>
      <div class="cb-card-body tight">
        <el-table :data="rows" size="small" border>
          <el-table-column prop="dataset" label="数据集" width="170" />
          <el-table-column prop="dataset_scope" label="数据集范围" width="110" />
          <el-table-column prop="subject_type" label="授权主体" width="110" />
          <el-table-column prop="subject_name" label="主体" width="160" />
          <el-table-column prop="access_level" label="级别" width="90" />
          <el-table-column prop="reason" label="原因" min-width="220" />
          <el-table-column label="时间" width="150"><template #default="{ row }">{{ fmt(row.created_at) }}</template></el-table-column>
        </el-table>
      </div>
    </section>

    <el-dialog v-model="dlg" title="新增数据授权" width="560px">
      <el-form :model="form" label-width="110px" size="small">
        <el-form-item label="数据集">
          <el-select v-model="form.dataset_id" style="width: 100%">
            <el-option v-for="d in datasets" :key="d.dataset_id" :label="`${d.code}（${d.access_scope}）`" :value="d.dataset_id" />
          </el-select>
        </el-form-item>
        <el-form-item label="主体类型">
          <el-select v-model="form.subject_type" style="width: 100%">
            <el-option label="用户" value="USER" /><el-option label="租户" value="TENANT" />
            <el-option label="角色" value="ROLE" /><el-option label="组织" value="ORG" />
          </el-select>
        </el-form-item>
        <el-form-item label="主体标识"><el-input v-model="form.subject_id" placeholder="用户ID / 租户码如 T0001" /></el-form-item>
        <el-form-item label="访问级别">
          <el-select v-model="form.access_level" style="width: 100%">
            <el-option label="READ（只读）" value="READ" /><el-option label="READ_WRITE（可写）" value="READ_WRITE" />
          </el-select>
        </el-form-item>
        <el-form-item label="授权原因"><el-input v-model="form.reason" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlg = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/data-hub/permission', 'grant-data-permission')" size="small" type="primary" :loading="busy" @click="grant">授权</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { datahubApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const rows = ref<any[]>([])
const iso = ref<any>({})
const access = ref<any>(null)
const datasets = ref<any[]>([])
const dlg = ref(false)
const busy = ref(false)
const probe = reactive<any>({ module: 'product_selection', min_quality: 0.5, include_test_data: true })
const form = reactive<any>({ dataset_id: null, subject_type: 'USER', subject_id: '', access_level: 'READ', reason: '' })

const fmt = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 16) : '—')

async function load () {
  const [p, i, d] = await Promise.all([datahubApi.permissions(), datahubApi.tenantIsolation(), datahubApi.datasets({ page_size: 100 })])
  rows.value = p || []
  iso.value = i || {}
  datasets.value = d.items || []
}
async function probeAccess () {
  busy.value = true
  try {
    access.value = await datahubApi.accessProducts({
      module: probe.module, min_quality: probe.min_quality,
      include_test_data: probe.include_test_data
    })
  } finally { busy.value = false }
}
async function grant () {
  if (!form.dataset_id || !form.subject_id) return ElMessage.warning('数据集与主体标识必填')
  busy.value = true
  try {
    await datahubApi.grant({ ...form })
    ElMessage.success('已授权')
    dlg.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '授权失败')
  } finally { busy.value = false }
}
onMounted(load)
</script>

<style scoped>
.grid { display: grid; grid-template-columns: 1.2fr 1fr; gap: 14px; margin-bottom: 14px; }
.hint { font-size: 12px; color: #94a3b8; }
.iso { display: flex; gap: 10px; margin-bottom: 10px; }
.ibox { flex: 1; border: 1px solid #e6f4ea; background: #f6fdf8; border-radius: 8px; padding: 10px 12px; }
.ibox.danger { border-color: #fde8e8; background: #fef6f6; }
.ibox b { font-size: 22px; display: block; }
.ibox span { font-size: 12px; color: #64748b; }
.probe { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 10px; }
.kv { display: flex; gap: 10px; font-size: 12px; padding: 3px 0; border-bottom: 1px dashed #eef1f4; }
.kv span { width: 140px; color: #94a3b8; }
.note { font-size: 12px; color: #64748b; margin-top: 8px; }
</style>
