<template>
  <div class="cb-page">
    <PageHeader title="数据集与版本"
      description="每个数据集保留 20 个元数据字段：上传人、时间、来源说明、原件、版本、字段结构、导入记录、权限范围。版本只追加，新导入绝不覆盖历史版本。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/datahub/datasets</el-tag>
        <el-tag size="small" type="warning">{{ meta.count || 20 }} 个元数据字段</el-tag>
      </template>
      <template #actions>
        <el-button size="small" @click="load">刷新</el-button>
        <el-button v-permission="buttonPermissionCode('/data-hub/datasets', 'manage-datasets')" size="small" type="primary" @click="openCreate">新建数据集</el-button>
      </template>
    </PageHeader>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">元数据字段契约</h3>
        <span class="hint">{{ meta.tenant_rule }}</span>
      </div>
      <div class="cb-card-body">
        <div class="meta-grid">
          <div v-for="(f, i) in meta.fields || []" :key="f.field" class="meta-item">
            <span class="idx">{{ i + 1 }}</span>
            <span class="name">{{ f.field }}</span>
            <span class="lbl">{{ f.label }}</span>
            <el-tag v-if="f.required" size="small" type="danger" effect="plain">必填</el-tag>
          </div>
        </div>
      </div>
    </section>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">数据集列表</h3>
        <div class="filters">
          <el-select v-model="f.pool_id" size="small" clearable placeholder="全部数据池" style="width: 170px" @change="load">
            <el-option v-for="p in pools" :key="p.id" :label="p.name" :value="p.id" />
          </el-select>
          <el-select v-model="f.data_type" size="small" clearable placeholder="全部类型" style="width: 130px" @change="load">
            <el-option v-for="t in types" :key="t" :label="t" :value="t" />
          </el-select>
          <el-checkbox v-model="f.only_authorized" size="small" @change="load">只看我有权限的</el-checkbox>
        </div>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="rows" size="small" border @row-click="openDetail">
          <el-table-column prop="code" label="编码" width="180" />
          <el-table-column prop="name" label="名称" min-width="170" />
          <el-table-column label="数据池" width="85">
            <template #default="{ row }">{{ poolName(row.data_pool_id) }}</template>
          </el-table-column>
          <el-table-column prop="data_type" label="类型" width="95" />
          <el-table-column label="版本" width="70">
            <template #default="{ row }">v{{ row.dataset_version }} / {{ row.schema_version }}</template>
          </el-table-column>
          <el-table-column label="行数" width="60"><template #default="{ row }">{{ row.row_count }}</template></el-table-column>
          <el-table-column label="权限" width="80">
            <template #default="{ row }">
              <el-tag size="small" :type="row.access_scope === 'PRIVATE' ? 'danger' : 'info'">{{ row.access_scope }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="tenant_id" label="租户" width="65" />
          <el-table-column label="质量" width="90"><template #default="{ row }"><StatusTag :status="row.quality_status" /></template></el-table-column>
          <el-table-column label="操作" width="115" fixed="right"><template #default="{ row }"><el-button v-permission="buttonPermissionCode('/data-hub/datasets', 'manage-datasets')" text type="primary" @click.stop="openEdit(row)">编辑</el-button><el-button v-permission="buttonPermissionCode('/data-hub/datasets', 'manage-datasets')" text type="danger" @click.stop="removeDataset(row)">删除</el-button></template></el-table-column>
          <el-table-column label="更新时间" width="90"><template #default="{ row }">{{ fmt(row.updated_at) }}</template></el-table-column>
        </el-table>
      </div>
    </section>

    <el-drawer v-model="drawer" :title="cur?.name || '数据集'" size="560px">
      <template v-if="cur">
        <div class="kv"><span>编码</span><b>{{ cur.code }}</b></div>
        <div class="kv"><span>说明</span><b>{{ cur.description || '—' }}</b></div>
        <div class="kv"><span>来源说明</span><b>{{ cur.source_note || '—' }}</b></div>
        <div class="kv"><span>负责人 / 上传人</span><b>{{ cur.owner || '—' }} · #{{ cur.uploaded_by || '—' }}</b></div>
        <div class="kv"><span>租户 / 组织</span><b>{{ cur.tenant_id }} / #{{ cur.organization_id }}</b></div>
        <div class="kv"><span>权限范围</span><b>{{ cur.access_scope }}（我可访问：{{ cur.authorized_for_me ? '是' : '否' }}）</b></div>
        <div class="kv"><span>更新策略</span><b>{{ cur.update_strategy }}</b></div>
        <h4 class="h4">版本历史（只追加，不覆盖）</h4>
        <el-table :data="cur.versions" size="small" border>
          <el-table-column label="版本" width="70"><template #default="{ row }">v{{ row.version }}</template></el-table-column>
          <el-table-column prop="row_count" label="行数" width="80" />
          <el-table-column prop="schema_version" label="字段版本" width="90" />
          <el-table-column label="导入批次" width="90"><template #default="{ row }">#{{ row.import_task_id || '—' }}</template></el-table-column>
          <el-table-column label="时间" width="140"><template #default="{ row }">{{ fmt(row.created_at) }}</template></el-table-column>
          <el-table-column prop="note" label="备注" min-width="120" />
        </el-table>
        <h4 class="h4">授权记录</h4>
        <el-table :data="cur.permissions" size="small" border>
          <el-table-column prop="subject_type" label="主体" width="100" />
          <el-table-column prop="subject_id" label="主体标识" width="110" />
          <el-table-column prop="access_level" label="级别" width="90" />
          <el-table-column prop="reason" label="原因" min-width="140" />
        </el-table>
        <div v-if="!cur.permissions?.length" class="cb-empty">暂无显式授权（PRIVATE 数据集仅上传者与管理员可见）</div>
      </template>
    </el-drawer>

    <el-dialog v-model="dlg" :title="editingId ? '编辑数据集' : '新建数据集'" width="640px">
      <el-form :model="form" label-width="110px" size="small">
        <el-form-item label="编码"><el-input v-model="form.code" placeholder="DS-XXX" /></el-form-item>
        <el-form-item label="名称"><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="说明"><el-input v-model="form.description" type="textarea" :rows="2" /></el-form-item>
        <el-form-item label="数据池">
          <el-select v-model="form.data_pool_id" style="width: 78%">
            <el-option v-for="p in pools" :key="p.id" :label="p.name" :value="p.id" />
          </el-select><el-button v-permission="poolManagePermissions" text type="primary" @click="poolDlg = true">新建数据池</el-button>
        </el-form-item>
        <el-form-item label="关联数据源">
          <el-select v-model="form.source_id" clearable placeholder="选择当前数据池的数据源" style="width: 78%" @change="selectSource">
            <el-option v-for="s in sourceOptions" :key="s.id" :label="`${s.name}（${s.access_method}）${s.license_note ? '' : ' · 缺许可说明'}`" :value="s.id" />
          </el-select><el-button v-permission="poolManagePermissions" text type="primary" :disabled="!form.data_pool_id" @click="sourceDlg = true">新建数据源</el-button>
        </el-form-item>
        <el-form-item label="数据性质">
          <el-radio-group v-model="form.is_test_data"><el-radio :value="true">测试数据</el-radio><el-radio :value="false">正式数据</el-radio></el-radio-group>
        </el-form-item>
        <el-alert v-if="!form.is_test_data" type="warning" :closable="false" show-icon title="正式数据应有真实授权依据和明确用途，禁止将演示数据标为正式数据。" />
        <el-form-item label="导入目标校验">
          <div class="checklist">
            <div v-for="item in importChecklist" :key="item.label" class="check-item">
              <el-tag size="small" :type="item.ok ? 'success' : 'danger'" effect="plain">{{ item.ok ? '通过' : '未通过' }}</el-tag>
              <span>{{ item.label }}</span>
            </div>
          </div>
        </el-form-item>
        <el-form-item v-if="selectedSource && !(selectedSource.license_note || '').trim()" label="补充许可说明">
          <div style="width: 100%">
            <el-alert type="error" :closable="false" show-icon title="所选数据源没有许可说明，无法作为正式导入目标（后端强制校验）。请填写真实合规依据，系统不会代填。" />
            <el-input v-model="licenseDraft" type="textarea" :rows="2" placeholder="例如：与数据提供方签署的采集授权范围与用途约定（仅填写真实依据）" style="margin-top: 6px" />
            <el-button v-permission="poolManagePermissions" size="small" type="primary" style="margin-top: 6px" :loading="busy" @click="saveLicenseNote">保存许可说明到数据源</el-button>
          </div>
        </el-form-item>
        <el-form-item v-else-if="selectedSource" label="数据源许可说明">
          <span class="small">{{ selectedSource.license_note }}</span>
        </el-form-item>
        <el-form-item label="数据类型">
          <el-select v-model="form.data_type" style="width: 100%">
            <el-option v-for="t in types" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
        <el-form-item label="权限范围">
          <el-select v-model="form.access_scope" style="width: 100%">
            <el-option label="PRIVATE（默认·企业内数据）" value="PRIVATE" />
            <el-option label="ORG（本组织）" value="ORG" />
            <el-option label="TENANT（同租户）" value="TENANT" />
          </el-select>
        </el-form-item>
        <el-form-item label="更新策略">
          <el-select v-model="form.update_strategy" style="width: 100%">
            <el-option label="APPEND（追加，历史不覆盖）" value="APPEND" />
            <el-option label="UPSERT（按主键更新）" value="UPSERT" />
            <el-option label="SNAPSHOT（快照）" value="SNAPSHOT" />
          </el-select>
        </el-form-item>
        <el-form-item label="来源说明"><el-input v-model="form.source_note" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlg = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/data-hub/datasets', 'manage-datasets')" size="small" type="primary" :loading="busy" @click="create">{{ editingId ? '保存' : '创建' }}</el-button>
      </template>
    </el-dialog>
    <el-dialog v-model="poolDlg" title="新建数据池" width="500px" append-to-body>
      <el-form label-width="100px" size="small">
        <el-form-item label="编码"><el-input v-model="poolForm.code" /></el-form-item>
        <el-form-item label="名称"><el-input v-model="poolForm.name" /></el-form-item>
        <el-form-item label="类型"><el-select v-model="poolForm.pool_type"><el-option label="国外" value="OUTSIDE" /><el-option label="国内" value="DOMESTIC" /></el-select></el-form-item>
      </el-form><template #footer><el-button @click="poolDlg=false">取消</el-button><el-button v-permission="poolManagePermissions" type="primary" :loading="childBusy" @click="createPool">创建并选择</el-button></template>
    </el-dialog>
    <el-dialog v-model="sourceDlg" title="新建关联数据源" width="560px" append-to-body>
      <el-form label-width="100px" size="small">
        <el-form-item label="编码"><el-input v-model="sourceForm.code" /></el-form-item><el-form-item label="名称"><el-input v-model="sourceForm.name" /></el-form-item>
        <el-form-item label="平台"><el-select v-model="sourceForm.platform_id" clearable><el-option v-for="p in catalog.platforms" :key="p.id" :label="p.name" :value="p.id" /></el-select></el-form-item>
        <el-form-item label="接入方式"><el-select v-model="sourceForm.access_method"><el-option v-for="m in catalog.access_methods" :key="m.code" :label="m.label" :value="m.code" /></el-select></el-form-item>
        <el-form-item label="许可说明"><el-input v-model="sourceForm.license_note" type="textarea" placeholder="仅填写真实许可依据" /></el-form-item>
      </el-form><template #footer><el-button @click="sourceDlg=false">取消</el-button><el-button v-permission="poolManagePermissions" type="primary" :loading="childBusy" @click="createSourceInline">创建并关联</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import { datahubApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const props = defineProps<{ quick?: string | null }>()
const poolManagePermissions = [buttonPermissionCode('/data-hub/pool-outside', 'manage-pool'), buttonPermissionCode('/data-hub/pool-domestic', 'manage-pool'), buttonPermissionCode('/data-hub/datasets', 'manage-pool')]
const rows = ref<any[]>([])
const pools = ref<any[]>([])
const sourceRows = ref<any[]>([])
const sourceOptions = computed(() => sourceRows.value.filter(s => s.pool_id === form.data_pool_id))
const meta = ref<any>({})
const cur = ref<any>(null)
const drawer = ref(false)
const dlg = ref(false)
const busy = ref(false)
const editingId = ref<number | null>(null)
const poolDlg = ref(false), sourceDlg = ref(false), childBusy = ref(false)
const catalog = ref<any>({ platforms: [], access_methods: [] })
const poolForm = reactive({ code: '', name: '', pool_type: 'OUTSIDE' })
const sourceForm = reactive<any>({ code: '', name: '', platform_id: null, access_method: 'COMPLIANT_CRAWL', license_note: '', access_scope: 'PRIVATE' })
const types = ['PRODUCT', 'PRICE', 'SUPPLIER', 'SUPPLY', 'MARKET', 'REVIEW', 'INTERNAL']
const f = reactive<Record<string, any>>({ pool_id: '', data_type: '', only_authorized: false })
const form = reactive<any>({ code: '', name: '', description: '', data_pool_id: null, source_id: null, platform_id: null, region_id: null, country_id: null, is_test_data: true, data_type: 'PRODUCT', access_scope: 'PRIVATE', update_strategy: 'APPEND', source_note: '' })
watch(() => form.data_pool_id, () => { form.source_id = null; form.platform_id = null; form.region_id = null; form.country_id = null })
function selectSource (id: number | null) {
  const source = sourceRows.value.find(s => s.id === id)
  form.platform_id = source?.platform_id || null
  form.region_id = source?.region_id || null
  form.country_id = source?.country_id || null
  licenseDraft.value = (source?.license_note || '').trim()
}
const selectedSource = computed(() => sourceRows.value.find(s => s.id === form.source_id) || null)
const licenseDraft = ref('')
// 与后端正式导入目标校验一致的实时提示；只提示，不代填许可。
const importChecklist = computed(() => {
  const pool = pools.value.find(p => p.id === form.data_pool_id)
  const src = selectedSource.value
  const platform = catalog.value.platforms.find((p: any) => p.id === form.platform_id)
  return [
    { label: '数据性质为正式数据', ok: form.is_test_data === false },
    { label: '数据池为已启用的国外数据池', ok: !!pool && pool.pool_type === 'OUTSIDE' && pool.is_active !== false },
    { label: '已关联数据源', ok: !!src },
    { label: '数据源状态为 ACTIVE', ok: !!src && src.status === 'ACTIVE' },
    { label: '数据源接入方式为合规采集（COMPLIANT_CRAWL）', ok: !!src && src.access_method === 'COMPLIANT_CRAWL' },
    { label: '数据源已填写真实许可说明', ok: !!src && !!(src.license_note || '').trim() },
    { label: '平台为 Amazon 且已启用', ok: !!platform && String(platform.code).toUpperCase().startsWith('AMAZON') && platform.is_active !== false },
    { label: '数据集平台与数据源平台一致', ok: !!src && !!platform && src.platform_id === platform.id }
  ]
})

const fmt = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 16) : '—')
const poolName = (id: number) => pools.value.find((p: any) => p.id === id)?.name || '—'

async function load () {
  const [d, p, m, sources, c] = await Promise.all([datahubApi.datasets({ page_size: 100, ...f }), datahubApi.pools(), datahubApi.metaFields(), datahubApi.sources({ page_size: 100 }), datahubApi.catalog()])
  catalog.value = c
  rows.value = d.items || []
  pools.value = p || []
  sourceRows.value = sources.items || []
  meta.value = m || {}
}
async function openDetail (row: any) {
  cur.value = await datahubApi.dataset(row.dataset_id)
  drawer.value = true
}
function resetDataset () { Object.assign(form, { code:'', name:'', description:'', data_pool_id:null, source_id:null, platform_id:null, region_id:null, country_id:null, is_test_data:true, data_type:'PRODUCT', access_scope:'PRIVATE', update_strategy:'APPEND', source_note:'' }) }
function openCreate () { resetDataset(); editingId.value = null; dlg.value = true }
async function openEdit (row: any) {
  try {
    const d = await datahubApi.dataset(row.dataset_id); resetDataset(); editingId.value = d.dataset_id
    form.data_pool_id = d.data_pool_id
    await new Promise(resolve => setTimeout(resolve, 0))
    for (const key of Object.keys(form)) if (key in d) form[key] = d[key]
    dlg.value = true
  } catch { ElMessage.error('无法读取数据集，请检查权限') }
}
function errorText (e: any, fallback: string) { const detail=e?.response?.data?.detail; return typeof detail === 'string' ? detail : e?.response?.data?.message || (e?.message === 'Network Error' ? '无法连接服务，请检查预览和后端是否运行' : fallback) }
async function removeDataset (row: any) {
  try { await ElMessageBox.confirm(`确定删除“${row.name}”？已有数据、版本或关联记录的数据集不能删除。`, '删除确认', { type:'warning' }) } catch { return }
  try { await datahubApi.deleteDataset(row.dataset_id); ElMessage.success('数据集已删除'); await load() } catch (e: any) { ElMessage.error(errorText(e,'删除失败')) }
}
async function createPool () {
  if (!poolForm.code.trim() || !poolForm.name.trim()) return ElMessage.warning('数据池编码和名称必填')
  childBusy.value=true
  try { const p=await datahubApi.createPool(poolForm); pools.value=await datahubApi.pools(); form.data_pool_id=p.id; poolDlg.value=false; ElMessage.success('数据池已创建并选择') }
  catch(e:any){ ElMessage.error(errorText(e,'创建数据池失败')) } finally { childBusy.value=false }
}
async function createSourceInline () {
  if (!sourceForm.code.trim() || !sourceForm.name.trim() || !form.data_pool_id) return ElMessage.warning('数据源编码和名称必填')
  childBusy.value=true
  try { const s=await datahubApi.createSource({...sourceForm,pool_id:form.data_pool_id}); sourceRows.value=(await datahubApi.sources({page_size:100})).items || []; form.source_id=s.id; selectSource(s.id); sourceDlg.value=false; ElMessage.success('数据源已创建并关联') }
  catch(e:any){ ElMessage.error(errorText(e,'创建数据源失败')) } finally { childBusy.value=false }
}
async function saveLicenseNote () {
  const src = selectedSource.value
  if (!src) return
  if (!licenseDraft.value.trim()) return ElMessage.warning('请填写真实许可依据，系统不会代填内容')
  busy.value = true
  try {
    await datahubApi.updateSource(src.id, {
      code: src.code, name: src.name, pool_id: src.pool_id, region_id: src.region_id,
      country_id: src.country_id, platform_id: src.platform_id, access_method: src.access_method,
      source_kind: src.source_kind, credibility: src.credibility, credibility_basis: src.credibility_basis,
      access_scope: src.access_scope, owner: src.owner, license_note: licenseDraft.value.trim(), status: src.status
    })
    sourceRows.value = (await datahubApi.sources({ page_size: 100 })).items || []
    ElMessage.success('许可说明已保存到数据源')
  } catch (e: any) { ElMessage.error(errorText(e, '保存许可说明失败')) }
  finally { busy.value = false }
}
// 从“导入国外数据池”进入时预置：国外数据池 + Amazon 数据源 + 正式数据。
async function prepareImportTarget () {
  await load()
  resetDataset()
  editingId.value = null
  const pool = pools.value.find(p => p.pool_type === 'OUTSIDE')
  // 先切数据池，等 pool_id 的 watcher 清空关联字段后再选数据源，避免被重置。
  if (pool) { form.data_pool_id = pool.id; await nextTick() }
  const amazon = catalog.value.platforms.find((p: any) => String(p.code).toUpperCase().startsWith('AMAZON'))
  sourceForm.platform_id = amazon?.id || null
  const candidates = sourceRows.value.filter(s => s.pool_id === form.data_pool_id)
  const src = candidates.find(s => s.platform_id === amazon?.id) || candidates[0]
  if (src) { form.source_id = src.id; selectSource(src.id) }
  form.is_test_data = false
  form.access_scope = 'ORG'
}
watch(() => props.quick, async (val) => {
  if (!val || !val.startsWith('import-target')) return
  await prepareImportTarget()
  dlg.value = true
})
// 管理弹窗使用 destroy-on-close，组件每次都是新挂载，需在挂载时处理已指定的快速创建。
onMounted(async () => {
  await load()
  if (props.quick && props.quick.startsWith('import-target')) {
    await prepareImportTarget()
    dlg.value = true
  }
})
async function create () {
  if (!form.code?.trim() || !form.name?.trim() || !form.data_pool_id) return ElMessage.warning('编码/名称/数据池必填')
  busy.value = true
  try {
    if (editingId.value) await datahubApi.updateDataset(editingId.value, { ...form })
    else await datahubApi.createDataset({ ...form })
    ElMessage.success(editingId.value ? '已保存' : '已创建')
    dlg.value = false
    await load()
  } catch (e: any) { ElMessage.error(errorText(e, '保存失败')) }
  finally { busy.value = false }
}

</script>

<style scoped>
.meta-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
.meta-item { display: flex; align-items: center; gap: 6px; font-size: 12px; border: 1px solid #eef1f4; border-radius: 6px; padding: 6px 8px; }
.meta-item .idx { color: #94a3b8; width: 16px; }
.meta-item .name { font-family: ui-monospace, monospace; color: #1f2d3d; }
.meta-item .lbl { color: #64748b; }
.filters { display: flex; gap: 8px; align-items: center; }
.checklist { display: flex; flex-direction: column; gap: 4px; width: 100%; }
.check-item { display: flex; align-items: center; gap: 8px; font-size: 12px; color: #475569; }
.hint { font-size: 12px; color: #94a3b8; }
.kv { display: flex; gap: 10px; font-size: 12px; padding: 4px 0; border-bottom: 1px dashed #eef1f4; }
.kv span { width: 110px; color: #94a3b8; }
.h4 { font-size: 13px; margin: 14px 0 6px; }
</style>
