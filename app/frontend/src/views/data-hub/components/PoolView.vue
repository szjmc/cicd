<template>
  <div class="cb-page">
    <PageHeader :title="title" :description="description">
      <template #meta>
        <el-tag size="small" type="info">数据源：/datahub/sources?pool_type={{ poolType }}</el-tag>
        <el-tag size="small" :type="poolType === 'OUTSIDE' ? 'primary' : 'success'">
          {{ poolType === 'OUTSIDE' ? '国外池' : '国内池' }}
        </el-tag>
      </template>
      <template #actions>
        <el-button size="small" @click="load">刷新</el-button>
        <el-button v-permission="buttonPermissionCode(permissionPath, 'manage-pool')" size="small" type="primary" @click="openCreate">新增数据源</el-button>
      </template>
    </PageHeader>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">数据源（池 / 地区 / 国家 / 平台 / 接入方式 各自独立）</h3>
        <div class="filters">
          <el-select v-model="f.region_id" size="small" clearable placeholder="地区" style="width: 110px" @change="load">
            <el-option v-for="r in catalog.regions" :key="r.id" :label="r.name" :value="r.id" />
          </el-select>
          <el-select v-model="f.country_id" size="small" clearable placeholder="国家/站点" style="width: 130px" @change="load">
            <el-option v-for="c in catalog.countries" :key="c.id" :label="`${c.name} ${c.code}`" :value="c.id" />
          </el-select>
          <el-select v-model="f.platform_id" size="small" clearable placeholder="平台" style="width: 140px" @change="load">
            <el-option v-for="p in catalog.platforms" :key="p.id" :label="p.name" :value="p.id" />
          </el-select>
          <el-select v-model="f.access_method" size="small" clearable placeholder="接入方式" style="width: 150px" @change="load">
            <el-option v-for="m in catalog.access_methods" :key="m.code" :label="m.label" :value="m.code" />
          </el-select>
          <el-input v-model="f.q" size="small" placeholder="搜索名称/编码" style="width: 160px" clearable @change="load" />
        </div>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="sources" size="small" border>
          <el-table-column prop="code" label="编码" width="150" />
          <el-table-column prop="name" label="名称" min-width="135" />
          <el-table-column label="国家/站点" width="90">
            <template #default="{ row }">{{ countryName(row.country_id) }}</template>
          </el-table-column>
          <el-table-column label="平台" width="85">
            <template #default="{ row }">{{ platformName(row.platform_id) }}</template>
          </el-table-column>
          <el-table-column label="接入方式" width="90">
            <template #default="{ row }"><el-tag size="small" type="info">{{ row.access_method_label }}</el-tag></template>
          </el-table-column>
          <el-table-column label="可信度" width="70">
            <template #default="{ row }">{{ (Number(row.credibility) * 100).toFixed(0) }}%</template>
          </el-table-column>
          <el-table-column label="权限" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="row.access_scope === 'PRIVATE' ? 'danger' : 'success'">{{ row.access_scope }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="credibility_basis" label="可信度依据" min-width="110" />
          <el-table-column label="许可依据" width="75"><template #default="{ row }"><el-tag size="small" :type="row.license_note?.trim() ? 'success' : 'warning'">{{ row.license_note?.trim() ? '已填写' : '未填写' }}</el-tag></template></el-table-column>
          <el-table-column prop="status" label="状态" width="70" />
          <el-table-column label="操作" width="100" fixed="right"><template #default="{ row }"><el-button v-permission="buttonPermissionCode(permissionPath, 'manage-pool')" size="small" text type="primary" @click="openEdit(row)">编辑</el-button><el-button v-permission="buttonPermissionCode(permissionPath, 'manage-pool')" size="small" text type="danger" @click="removeSource(row)">删除</el-button></template></el-table-column>
        </el-table>
      </div>
    </section>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">该池下的数据集</h3>
        <div><el-button v-permission="buttonPermissionCode('/data-hub/datasets', 'manage-datasets')" size="small" type="primary" @click="openDatasetCreate">新建关联数据集</el-button><el-button size="small" text @click="$router.push('/data-hub/datasets')">数据集管理 →</el-button></div>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="datasets" size="small" border>
          <el-table-column prop="code" label="数据集" width="195" />
          <el-table-column prop="name" label="名称" min-width="195" />
          <el-table-column prop="data_type" label="类型" width="100" />
          <el-table-column label="版本" width="70">
            <template #default="{ row }">v{{ row.dataset_version }}</template>
          </el-table-column>
          <el-table-column label="行数" width="80">
            <template #default="{ row }">{{ row.row_count }}</template>
          </el-table-column>
          <el-table-column label="质量" width="100">
            <template #default="{ row }"><StatusTag :status="row.quality_status" /></template>
          </el-table-column>
          <el-table-column label="权限范围" width="110">
            <template #default="{ row }"><el-tag size="small" :type="row.access_scope === 'PRIVATE' ? 'danger' : 'info'">{{ row.access_scope }}</el-tag></template>
          </el-table-column>
          <el-table-column label="更新策略" width="110" prop="update_strategy" />
          <el-table-column v-if="poolType === 'OUTSIDE'" label="观测数据" width="100"><template #default="{ row }"><el-button size="small" text @click="loadObservations(row)">查看</el-button></template></el-table-column>
        </el-table>
      </div>
    </section>

    <section v-if="observationsDataset" class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">Amazon 观测记录 · {{ observationsDataset.name }}</h3><el-button text size="small" @click="observationsDataset = null">收起</el-button></div>
      <div class="cb-card-body">
        <p class="observation-note">仅展示导入此数据集的 Amazon 观测记录（最多 200 条）；标准化记录不会自动进入统一商品资产，缺失值不推测。</p>
        <el-table :data="observations" size="small" border empty-text="暂无 Amazon 观测记录">
          <el-table-column label="图片" width="70"><template #default="{ row }"><img v-if="safeImage(row.image_url)" :src="row.image_url" class="obs-image" alt="商品图片" referrerpolicy="no-referrer" /><span v-else>—</span></template></el-table-column>
          <el-table-column prop="asin" label="ASIN" width="115" />
          <el-table-column prop="title" label="商品名称" min-width="220" />
          <el-table-column label="品牌" min-width="110"><template #default="{ row }">{{ row.brand || '未知' }}</template></el-table-column>
          <el-table-column label="原价（未换汇）" min-width="145"><template #default="{ row }">{{ row.price == null ? '未知' : `${row.price_raw || row.price}（${row.currency || '币种未确认'}）` }}</template></el-table-column>
          <el-table-column label="评分 / 评论" width="130"><template #default="{ row }">{{ row.rating ?? '未知' }} / {{ row.review_count ?? '未知' }}</template></el-table-column>
          <el-table-column prop="snapshot_date" label="快照日期" width="115" />
          <el-table-column prop="parse_method" label="解析方式" width="95" />
        </el-table>
      </div>
    </section>

    <el-dialog v-model="dlg" :title="editingId ? '编辑数据源' : '新增数据源'" width="620px">
      <el-form :model="form" label-width="110px" size="small">
        <el-form-item label="编码"><el-input v-model="form.code" placeholder="SRC-XXX" /></el-form-item>
        <el-form-item label="名称"><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="数据池"><el-select v-model="form.pool_id" style="width:100%" :disabled="!!editingId"><el-option v-for="p in matchingPools" :key="p.id" :label="p.name" :value="p.id" /></el-select></el-form-item>
        <el-form-item label="地区">
          <el-select v-model="form.region_id" style="width: 100%">
            <el-option v-for="r in catalog.regions" :key="r.id" :label="r.name" :value="r.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="国家">
          <el-select v-model="form.country_id" style="width: 100%">
            <el-option v-for="c in catalog.countries" :key="c.id" :label="`${c.name} ${c.code}`" :value="c.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="平台">
          <el-select v-model="form.platform_id" style="width: 100%">
            <el-option v-for="p in catalog.platforms" :key="p.id" :label="`${p.name}（${p.api_capability}）`" :value="p.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="接入方式">
          <el-select v-model="form.access_method" style="width: 100%">
            <el-option v-for="m in catalog.access_methods" :key="m.code" :label="m.label" :value="m.code" />
          </el-select>
        </el-form-item>
        <el-form-item label="可信度"><el-slider v-model="form.credibility" :min="0" :max="1" :step="0.05" show-input /></el-form-item>
        <el-form-item label="可信度依据"><el-input v-model="form.credibility_basis" type="textarea" :rows="2" /></el-form-item>
        <el-form-item label="许可说明"><el-input v-model="form.license_note" type="textarea" :rows="2" placeholder="填写实际授权或许可依据；无依据不要声明已获授权" /></el-form-item>
        <el-form-item v-if="editingId" label="状态"><el-select v-model="form.status" style="width:100%"><el-option label="启用" value="ACTIVE" /><el-option label="暂停" value="PAUSED" /><el-option label="停用" value="RETIRED" /></el-select></el-form-item>
        <el-form-item label="权限范围">
          <el-select v-model="form.access_scope" style="width: 100%">
            <el-option label="PRIVATE（默认，企业内数据）" value="PRIVATE" />
            <el-option label="ORG（本组织）" value="ORG" />
            <el-option label="TENANT（同租户）" value="TENANT" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlg = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode(permissionPath, 'manage-pool')" size="small" type="primary" :loading="busy" @click="create">保存</el-button>
      </template>
    </el-dialog>
    <el-dialog v-model="datasetDlg" title="新建关联数据集" width="560px">
      <el-form label-width="110px" size="small">
        <el-form-item label="编码"><el-input v-model="datasetForm.code" /></el-form-item>
        <el-form-item label="名称"><el-input v-model="datasetForm.name" /></el-form-item>
        <el-form-item label="数据池"><el-select v-model="datasetForm.data_pool_id" style="width:100%"><el-option v-for="p in matchingPools" :key="p.id" :label="p.name" :value="p.id" /></el-select></el-form-item>
        <el-form-item label="关联数据源"><el-select v-model="datasetForm.source_id" clearable style="width:78%" @change="selectDatasetSource"><el-option v-for="s in datasetSources" :key="s.id" :label="s.name" :value="s.id" /></el-select><el-button v-permission="buttonPermissionCode(permissionPath, 'manage-pool')" text type="primary" :disabled="!datasetForm.data_pool_id" @click="openSourceForDataset">新建数据源</el-button></el-form-item>
        <el-form-item label="数据性质"><el-radio-group v-model="datasetForm.is_test_data"><el-radio :value="true">测试数据</el-radio><el-radio :value="false">正式数据</el-radio></el-radio-group></el-form-item>
        <el-alert v-if="!datasetForm.is_test_data" type="warning" :closable="false" title="正式数据必须有真实授权依据；不得将演示数据标为正式。" />
        <el-form-item label="权限范围"><el-select v-model="datasetForm.access_scope"><el-option label="PRIVATE" value="PRIVATE" /><el-option label="ORG" value="ORG" /><el-option label="TENANT" value="TENANT" /></el-select></el-form-item>
      </el-form><template #footer><el-button @click="datasetDlg=false">取消</el-button><el-button v-permission="buttonPermissionCode('/data-hub/datasets', 'manage-datasets')" type="primary" :loading="busy" @click="createDatasetInline">创建</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import { datahubApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const props = defineProps<{ poolType: 'OUTSIDE' | 'DOMESTIC' }>()
const permissionPath = computed(() => props.poolType === 'OUTSIDE' ? '/data-hub/pool-outside' : '/data-hub/pool-domestic')
const catalog = ref<any>({ regions: [], countries: [], platforms: [], access_methods: [] })
const sources = ref<any[]>([])
const datasets = ref<any[]>([])
const observations = ref<any[]>([])
const observationsDataset = ref<any>(null)
async function loadObservations (row: any) {
  try {
    observations.value = await datahubApi.amazonObservations(row.dataset_id)
    observationsDataset.value = row
  } catch { ElMessage.error('无法查看观测记录，请检查数据集访问权限') }
}
function safeImage (url: unknown) {
  if (typeof url !== 'string') return false
  try { return new URL(url).protocol === 'https:' } catch { return false }
}
const busy = ref(false)
const dlg = ref(false)
const editingId = ref<number | null>(null)
const datasetDlg = ref(false)
const createSourceForDataset = ref(false)
const datasetForm = reactive<any>({code:'', name:'', data_pool_id:null, source_id:null, platform_id:null, region_id:null, country_id:null, is_test_data:true, data_type:'PRODUCT', access_scope:'PRIVATE', update_strategy:'APPEND'})
const matchingPools = computed(() => (catalog.value.pools || []).filter((p: any) => p.pool_type === props.poolType))
const datasetSources = computed(() => sources.value.filter((s:any) => s.pool_id === datasetForm.data_pool_id))
watch(() => datasetForm.data_pool_id, () => { datasetForm.source_id=null; datasetForm.platform_id=null; datasetForm.region_id=null; datasetForm.country_id=null })
function selectDatasetSource (id: number | null) { const s=sources.value.find((x:any)=>x.id===id); datasetForm.platform_id=s?.platform_id || null; datasetForm.region_id=s?.region_id || null; datasetForm.country_id=s?.country_id || null }
function openSourceForDataset () { openCreate(); form.pool_id=datasetForm.data_pool_id; createSourceForDataset.value=true }
function openDatasetCreate () { Object.assign(datasetForm, {code:'', name:'', data_pool_id:matchingPools.value[0]?.id || null, source_id:null, platform_id:null, region_id:null, country_id:null, is_test_data:true, data_type:'PRODUCT', access_scope:'PRIVATE', update_strategy:'APPEND'}); datasetDlg.value=true }
async function createDatasetInline () {
  if (!datasetForm.code.trim() || !datasetForm.name.trim() || !datasetForm.data_pool_id) return ElMessage.warning('编码、名称和数据池必填')
  busy.value=true
  try { await datahubApi.createDataset({...datasetForm}); datasetDlg.value=false; ElMessage.success('数据集已创建'); await load() }
  catch(e:any) { ElMessage.error(errorText(e, '创建数据集失败')) } finally { busy.value=false }
} 
const f = reactive<Record<string, any>>({ region_id: '', country_id: '', platform_id: '', access_method: '', q: '' })
const form = reactive<any>({ code: '', name: '', region_id: null, country_id: null, platform_id: null, access_method: 'FILE_XLSX', credibility: 0.7, credibility_basis: '', license_note: '', access_scope: 'PRIVATE' })

const title = computed(() => (props.poolType === 'OUTSIDE' ? '国外数据池' : '国内数据池'))
const description = computed(() => (props.poolType === 'OUTSIDE'
  ? '北美 / 欧洲 / 亚太 / 其他；可按国家、站点、平台、类目、来源筛选。第一版重点 Amazon US，但模型保留任意国家站点扩展。'
  : '国内电商、1688 供应链、国内供应商资料与报价、企业内部商品与采购数据。企业内数据默认私有，不跨租户开放。'))

const countryName = (id: number) => catalog.value.countries.find((c: any) => c.id === id)?.name || '—'
const platformName = (id: number) => catalog.value.platforms.find((p: any) => p.id === id)?.name || '—'

async function load () {
  const [c, s, d] = await Promise.all([
    datahubApi.catalog(),
    datahubApi.sources({ pool_type: props.poolType, page_size: 100, ...f }),
    datahubApi.datasets({ page_size: 100 })
  ])
  catalog.value = c
  sources.value = s.items || []
  const poolIds = new Set((c.pools || []).filter((p: any) => p.pool_type === props.poolType).map((p: any) => p.id))
  datasets.value = (d.items || []).filter((x: any) => poolIds.has(x.data_pool_id))
}

function resetForm () {
  Object.assign(form, { code: '', name: '', pool_id: null, region_id: null, country_id: null, platform_id: null,
    access_method: 'FILE_XLSX', source_kind: 'EXTERNAL', credibility: 0.7, credibility_basis: '', license_note: '',
    access_scope: 'PRIVATE', owner: null, status: 'ACTIVE' })
}
function openCreate () {
  resetForm(); editingId.value = null; createSourceForDataset.value = false
  form.pool_id = (catalog.value.pools || []).find((p: any) => p.pool_type === props.poolType)?.id
  dlg.value = true
}
function openEdit (row: any) {
  resetForm(); editingId.value = row.id
  for (const key of Object.keys(form)) if (key in row) form[key] = row[key]
  dlg.value = true
}
function errorText (e: any, fallback: string) {
  const detail = e?.response?.data?.detail
  return typeof detail === 'string' ? detail : e?.response?.data?.message || fallback
}
async function removeSource (row: any) {
  try { await ElMessageBox.confirm(`确定删除数据源“${row.name}”？已被引用的数据源不能删除，请改为停用。`, '删除确认', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }) }
  catch { return }
  try { await datahubApi.deleteSource(row.id); ElMessage.success('已删除数据源'); await load() }
  catch (e: any) { ElMessage.error(errorText(e, '删除失败')) }
}
async function create () {
  if (!form.code?.trim() || !form.name?.trim() || !form.pool_id) return ElMessage.warning('编码、名称及数据池必填')
  busy.value = true
  try {
    let created: any = null
    if (editingId.value) await datahubApi.updateSource(editingId.value, { ...form })
    else { const { status, ...payload } = form; created = await datahubApi.createSource(payload) }
    ElMessage.success(editingId.value ? '已更新数据源' : '已创建数据源')
    dlg.value = false
    await load()
    if (created && createSourceForDataset.value) { datasetForm.source_id = created.id; selectDatasetSource(created.id) }
    createSourceForDataset.value = false
  } catch (e: any) { ElMessage.error(errorText(e, '保存失败')) }
  finally { busy.value = false }
}

onMounted(load)
</script>

<style scoped>
.filters { display: flex; gap: 8px; flex-wrap: wrap; }
.obs-image { width: 45px; height: 45px; object-fit: contain; }
.observation-note { color: #64748b; font-size: 13px; margin: 0 0 12px; }
</style>
