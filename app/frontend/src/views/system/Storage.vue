<template>
  <div class="cb-page">
    <PageHeader title="文件与对象存储"
      description="MinIO 是唯一生产实现：上传后落对象表（含 content_hash），下载与删除都校验组织隔离，哈希可随时回验。演示环境用 test_stub 替身，接口与生产一致。">
      <template #actions>
        <el-input v-model="q" placeholder="按文件名搜索" size="small" style="width: 160px" clearable
          @keyup.enter="reload" @clear="reload" />
        <el-select v-model="bucket" placeholder="全部桶" size="small" clearable style="width: 140px" @change="reload">
          <el-option v-for="b in buckets" :key="b" :label="b" :value="b" />
        </el-select>
        <el-button @click="reload">刷新</el-button>
        <el-button v-permission="buttonPermissionCode('/system/storage', 'upload-file')" type="primary" @click="uploadOpen = true">上传文件</el-button>
      </template>
    </PageHeader>

    <div class="cb-grid cols-4">
      <StatTile label="存储模式" :value="status.mode || '—'"
        :sub="status.production ? '生产实现：MinIO' : '替身实现（接口一致）'"
        :tone="status.production ? 'success' : 'warning'" />
      <StatTile label="对象数" :value="String(total)" hint="不含已删除（软删）" />
      <StatTile label="总体积" :value="totalSize" hint="file_size 之和" />
      <StatTile label="桶" :value="String(bucketNames.length)" :sub="bucketNames.join(' / ') || '—'" />
    </div>

    <el-tabs v-model="tab" class="store-tabs">
      <el-tab-pane label="对象列表" name="objects">
        <DataTable title="对象列表" :rows="objects" :total="total" :page="page" :page-size="pageSize"
          :loading="loading" :sub="`共 ${total} 个对象`" empty-text="还没有上传文件"
          empty-hint="上传后会写入对象表并记录 content_hash" @page="onPage" @size="onSize">
          <el-table :data="objects" size="small">
            <el-table-column prop="id" label="#" width="60" />
            <el-table-column label="文件名" min-width="170" show-overflow-tooltip>
              <template #default="{ row }">
                <el-tooltip :content="`${row.filename} · ${row.content_type || '未知类型'}`" placement="top">
                  <span>{{ row.filename }}</span>
                </el-tooltip>
              </template>
            </el-table-column>
            <el-table-column prop="bucket_name" label="桶" width="132">
              <template #default="{ row }"><span class="cb-mono">{{ row.bucket_name }}</span></template>
            </el-table-column>
            <el-table-column prop="category" label="分类" width="124" />
            <el-table-column label="大小" width="90" align="right">
              <template #default="{ row }">{{ human(row.file_size) }}</template>
            </el-table-column>
            <el-table-column label="状态" width="106">
              <template #default="{ row }"><StatusTag :status="row.upload_status" /></template>
            </el-table-column>
            <el-table-column label="哈希" width="118">
              <template #default="{ row }">
                <el-tooltip :content="row.file_hash || '—'" placement="top">
                  <span class="cb-mono hash">{{ (row.file_hash || '—').slice(0, 10) }}</span>
                </el-tooltip>
              </template>
            </el-table-column>
            <el-table-column label="上传时间" width="152">
              <template #default="{ row }"><span class="cb-muted">{{ fmt(row.created_at) }}</span></template>
            </el-table-column>
            <el-table-column label="操作" width="164" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="verify(row)">校验</el-button>
                <el-button link type="primary" size="small" @click="download(row)">下载</el-button>
                <el-button v-permission="buttonPermissionCode('/system/storage', 'delete-file')" link type="danger" size="small" @click="remove(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </DataTable>
      </el-tab-pane>

      <el-tab-pane label="访问日志" name="logs">
        <DataTable title="访问日志" :rows="logs" :total="logTotal" :page="logPage" :page-size="logPageSize"
          :loading="logLoading" sub="下载/删除/校验都会留痕" empty-text="暂无访问记录"
          @page="onLogPage" @size="onLogSize">
          <el-table :data="logs" size="small">
            <el-table-column prop="id" label="#" width="70" />
            <el-table-column prop="object_id" label="对象" width="90" />
            <el-table-column prop="action" label="动作" width="130">
              <template #default="{ row }"><el-tag size="small" type="info">{{ row.action }}</el-tag></template>
            </el-table-column>
            <el-table-column prop="user_id" label="用户" width="90" />
            <el-table-column prop="ip" label="IP" width="150" />
            <el-table-column label="时间" min-width="180">
              <template #default="{ row }">{{ fmt(row.created_at) }}</template>
            </el-table-column>
          </el-table>
        </DataTable>
      </el-tab-pane>

      <el-tab-pane label="维护" name="ops">
        <section class="cb-card">
          <div class="cb-card-head"><h3 class="cb-card-title">存储状态</h3></div>
          <div class="cb-card-body">
            <pre class="json">{{ pretty(status) }}</pre>
            <div class="ops-row">
              <el-button @click="ensure">确保桶存在</el-button>
              <el-button @click="cleanup">清理孤儿上传</el-button>
              <span class="cb-muted">孤儿清理会删除超过指定时长仍未 COMMITTED 的上传记录</span>
            </div>
          </div>
        </section>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="uploadOpen" title="上传文件" width="520px">
      <el-form label-width="86px">
        <el-form-item label="文件"><input v-permission="buttonPermissionCode('/system/storage', 'upload-file')" type="file" @change="onFile" /></el-form-item>
        <el-form-item label="桶">
          <el-select v-model="uploadForm.bucket" style="width: 100%">
            <el-option v-for="b in buckets" :key="b" :label="b" :value="b" />
          </el-select>
        </el-form-item>
        <el-form-item label="分类">
          <el-select v-model="uploadForm.category" style="width: 100%">
            <el-option v-for="c in ['DOCUMENT', 'KNOWLEDGE', 'EVIDENCE', 'CONTENT', 'MODEL']" :key="c" :label="c" :value="c" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="uploadOpen = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/system/storage', 'upload-file')" type="primary" :loading="uploading" @click="doUpload">上传</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import StatusTag from '@/components/StatusTag.vue'
import DataTable from '@/components/DataTable.vue'
import { storageApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const status = ref<any>({})
const objects = ref<any[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)
const q = ref('')
const bucket = ref<string | undefined>()
const buckets = ref<string[]>(['cbh-documents', 'cbh-products', 'cbh-content', 'cbh-exports', 'cbh-models', 'cbh-temp'])
const tab = ref('objects')

const logs = ref<any[]>([])
const logTotal = ref(0)
const logPage = ref(1)
const logPageSize = ref(20)
const logLoading = ref(false)

const uploadOpen = ref(false)
const uploading = ref(false)
const uploadForm = reactive<any>({ bucket: 'cbh-documents', category: 'DOCUMENT' })
let picked: File | null = null

const totalSize = computed(() => human(objects.value.reduce((a, o) => a + (o.file_size || 0), 0)))
const bucketNames = computed(() => (status.value.buckets_expected as string[]) || buckets.value)

function human(v: any) {
  const n = Number(v || 0)
  if (n < 1024) return n + ' B'
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB'
  return (n / 1024 / 1024).toFixed(2) + ' MB'
}
function fmt(v?: string) { return v ? v.replace('T', ' ').slice(0, 19) : '—' }
function pretty(v: any) { return JSON.stringify(v, null, 2) }

async function reload() {
  loading.value = true
  try {
    const res = await storageApi.objects({
      page: page.value, page_size: pageSize.value,
      ...(bucket.value ? { bucket: bucket.value } : {}),
      ...(q.value ? { q: q.value } : {})
    })
    objects.value = res.items || []
    total.value = res.total || 0
  } finally { loading.value = false }
}

async function loadLogs() {
  logLoading.value = true
  try {
    const res = await storageApi.accessLogs({ page: logPage.value, page_size: logPageSize.value })
    logs.value = res.items || []
    logTotal.value = res.total || 0
  } finally { logLoading.value = false }
}

function onPage(p: number) { page.value = p; reload() }
function onSize(s: number) { pageSize.value = s; page.value = 1; reload() }
function onLogPage(p: number) { logPage.value = p; loadLogs() }
function onLogSize(s: number) { logPageSize.value = s; logPage.value = 1; loadLogs() }

async function verify(row: any) {
  const res: any = await storageApi.verify(row.id)
  if (res?.match) ElMessage.success(`哈希校验通过（${String(res.actual || res.file_hash || '').slice(0, 12)}）`)
  else ElMessage.warning(`哈希不一致：${res?.expected?.slice?.(0, 12) || ''} ≠ ${res?.actual?.slice?.(0, 12) || ''}`)
  await loadLogs()
}

function download(row: any) {
  window.open(storageApi.downloadUrl(row.id), '_blank')
}

async function remove(row: any) {
  await storageApi.remove(row.id)
  ElMessage.success('对象已删除')
  await reload()
}

function onFile(e: Event) {
  picked = (e.target as HTMLInputElement).files?.[0] || null
}

async function doUpload() {
  if (!picked) { ElMessage.warning('请选择文件'); return }
  uploading.value = true
  try {
    await storageApi.upload(picked, { bucket: uploadForm.bucket, category: uploadForm.category })
    ElMessage.success('上传成功')
    uploadOpen.value = false
    picked = null
    await reload()
  } finally { uploading.value = false }
}

async function ensure() {
  const res: any = await storageApi.ensureBuckets()
  ElMessage.success('桶已就绪')
  status.value = { ...status.value, ...res }
}

async function cleanup() {
  const res: any = await storageApi.cleanup(60)
  ElMessage.success(`已清理 ${res?.deleted ?? 0} 条孤儿上传`)
}

onMounted(async () => {
  const st: any = await storageApi.status()
  status.value = st
  if (Array.isArray(st?.buckets_expected) && st.buckets_expected.length) buckets.value = st.buckets_expected
  await reload()
  await loadLogs()
})
</script>

<style scoped>
.store-tabs { margin-top: 12px; }
.hash { font-size: 10.5px; color: var(--cb-text-secondary); }
.json { font-family: var(--cb-font-mono); font-size: 10.5px; line-height: 1.55; background: var(--cb-surface-2);
  border: 1px solid var(--cb-border); border-radius: 8px; padding: 10px; max-height: 240px; overflow: auto; white-space: pre-wrap; }
.ops-row { display: flex; align-items: center; gap: 10px; margin-top: 10px; font-size: 11px; }
</style>
