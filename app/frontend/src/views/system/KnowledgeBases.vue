<template>
  <div class="cb-page">
    <PageHeader title="RAG 知识库"
      description="MinIO 原文 → 解析 → 切片 → Embedding → 向量库（Milvus / 本地）。检索结果会回查 PostgreSQL 业务事实，商品与订单不得由向量库编造。">
      <template #actions>
        <el-button @click="reload">刷新</el-button>
        <el-button v-permission="buttonPermissionCode('/system/knowledge-bases', 'manage-knowledge-documents')" type="primary" @click="openIngest">上传文档入库</el-button>
      </template>
    </PageHeader>

    <div class="stat-row">
      <div class="cb-card stat"><div class="stat-label">知识库</div><div class="stat-value">{{ stats.bases || 0 }}</div></div>
      <div class="cb-card stat"><div class="stat-label">文档</div><div class="stat-value">{{ stats.documents || 0 }}</div></div>
      <div class="cb-card stat"><div class="stat-label">切片</div><div class="stat-value">{{ stats.chunks || 0 }}</div></div>
      <div class="cb-card stat"><div class="stat-label">向量</div><div class="stat-value">{{ stats.vectors || 0 }}</div></div>
      <div class="cb-card stat">
        <div class="stat-label">向量库</div>
        <div class="stat-value small">{{ stats.vector_provider }}</div>
        <div class="stat-note" :class="stats.production_ready ? 'ok' : 'warn'">
          {{ stats.production_ready ? '生产可用' : '本地实现（非 Milvus）' }}
        </div>
      </div>
    </div>

    <div class="two-col">
      <section class="cb-card cb-span">
        <div class="cb-card-head">
          <h3 class="cb-card-title">文档</h3>
          <el-select v-model="statusFilter" size="small" clearable placeholder="全部状态" style="width: 130px" @change="loadDocs">
            <el-option label="INDEXED" value="INDEXED" />
            <el-option label="FAILED" value="FAILED" />
            <el-option label="DELETED" value="DELETED" />
          </el-select>
        </div>
        <div class="cb-card-body tight">
          <el-table :data="docs" size="small" v-loading="loadingDocs" max-height="420">
            <el-table-column prop="title" label="标题" min-width="180" show-overflow-tooltip />
            <el-table-column prop="doc_type" label="类型" width="90" />
            <el-table-column label="状态" width="96">
              <template #default="{ row }">
                <el-tag size="small" :type="row.status === 'INDEXED' ? 'success' : row.status === 'FAILED' ? 'danger' : 'info'">
                  {{ row.status }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="chunk_count" label="切片" width="70" align="right" />
            <el-table-column prop="parser" label="解析器" width="90" />
            <el-table-column label="操作" width="120">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="viewChunks(row)">切片</el-button>
                <el-button v-permission="buttonPermissionCode('/system/knowledge-bases', 'manage-knowledge-documents')" link type="danger" size="small" @click="removeDoc(row)">下线</el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">检索测试</h3>
          <span class="cb-muted">含事实回查</span></div>
        <div class="cb-card-body">
          <div class="search-row">
            <el-input v-model="query" placeholder="例如：30 天内可以退货吗？订单 MOCK-20260820-00001 到哪了" @keyup.enter="doSearch" />
            <el-button type="primary" @click="doSearch" :loading="searching">检索</el-button>
          </div>
          <div v-if="result" class="fact" :class="result.fact_check?.ok ? 'ok' : 'warn'">
            事实回查：{{ result.fact_check?.ok ? '全部命中 PostgreSQL 事实' : '发现未核实编号 ' + (result.fact_check?.mismatches || []).join(', ') }}
            <span class="cb-muted">· source={{ result.fact_check?.source }} · {{ result.count }} 条命中</span>
          </div>
          <div v-for="h in result?.hits || []" :key="h.chunk_id" class="hit">
            <div class="hit-head">
              <span class="hit-title">{{ h.title }}</span>
              <span class="hit-score cb-mono">{{ h.score }}</span>
            </div>
            <div class="hit-text">{{ h.text }}</div>
          </div>
        </div>
      </section>
    </div>

    <el-dialog v-model="ingestOpen" title="上传文档入库" width="520px">
      <el-form label-width="90px">
        <el-form-item label="标题"><el-input v-model="form.title" placeholder="退货政策 v2" /></el-form-item>
        <el-form-item label="知识库">
          <el-select v-model="form.knowledge_base_id" placeholder="默认知识库" clearable style="width: 100%">
            <el-option v-for="b in bases" :key="b.id" :label="`${b.name} (${b.code})`" :value="b.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="类型">
          <el-select v-model="form.doc_type" style="width: 100%">
            <el-option v-for="t in ['FAQ', 'POLICY', 'MANUAL', 'PRODUCT', 'OTHER']" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
        <el-form-item label="文件">
          <input v-permission="buttonPermissionCode('/system/knowledge-bases', 'upload-file')" type="file" @change="onFile" />
          <div class="cb-muted" style="font-size: 11px">支持 txt / md / csv / json / html / pdf / docx；旧 .doc 与扫描 PDF 会明确报错</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="ingestOpen = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/system/knowledge-bases', 'manage-knowledge-documents')" type="primary" :loading="ingesting" @click="submitIngest">解析入库</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="chunkDrawer" title="文档切片" size="46%">
      <div v-for="c in chunks" :key="c.id" class="chunk">
        <div class="chunk-head cb-mono">#{{ c.chunk_index }} · {{ c.char_start }}–{{ c.char_end }} · ~{{ c.token_estimate }} tok</div>
        <div class="chunk-text">{{ c.content }}</div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { fileApi, knowledgeApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const stats = ref<any>({})
const docs = ref<any[]>([])
const bases = ref<any[]>([])
const chunks = ref<any[]>([])
const statusFilter = ref<string | undefined>()
const loadingDocs = ref(false)
const query = ref('')
const searching = ref(false)
const result = ref<any>(null)
const ingestOpen = ref(false)
const ingesting = ref(false)
const chunkDrawer = ref(false)
const form = reactive<any>({ title: '', knowledge_base_id: undefined, doc_type: 'FAQ' })
let pickedFile: File | null = null

async function reload() {
  const [s, b] = await Promise.all([knowledgeApi.stats(), knowledgeApi.bases()])
  stats.value = s
  bases.value = b
  await loadDocs()
}

async function loadDocs() {
  loadingDocs.value = true
  try {
    docs.value = await knowledgeApi.documents(statusFilter.value ? { status: statusFilter.value } : undefined)
  } finally { loadingDocs.value = false }
}

async function doSearch() {
  if (!query.value.trim()) return
  searching.value = true
  try { result.value = await knowledgeApi.search({ query: query.value, top_k: 5 }) }
  finally { searching.value = false }
}

async function viewChunks(row: any) {
  const d = await knowledgeApi.document(row.id)
  chunks.value = d.chunks || []
  chunkDrawer.value = true
}

async function removeDoc(row: any) {
  await knowledgeApi.remove(row.id)
  ElMessage.success('文档已下线')
  await reload()
}

function openIngest() { ingestOpen.value = true }
function onFile(e: Event) {
  const f = (e.target as HTMLInputElement).files?.[0]
  pickedFile = f || null
  if (f && !form.title) form.title = f.name
}

async function submitIngest() {
  if (!pickedFile || !form.title) { ElMessage.warning('请选择文件并填写标题'); return }
  ingesting.value = true
  try {
    const up: any = await fileApi.upload(pickedFile, { bucket: 'cbh-documents', category: 'KNOWLEDGE' })
    const doc: any = await knowledgeApi.ingest({ ...form, object_id: up.id })
    ElMessage.success(`已切片入库：${doc.chunk_count} 个切片`)
    ingestOpen.value = false
    pickedFile = null
    form.title = ''
    await reload()
  } catch (e: any) {
    ElMessage.error(e?.message || '入库失败')
  } finally { ingesting.value = false }
}

onMounted(reload)
</script>

<style scoped>
.stat-row { display: grid; grid-template-columns: repeat(5, 1fr); gap: 12px; margin-bottom: 12px; }
.stat { padding: 14px 16px; }
.stat-label { font-size: 11.5px; color: var(--cb-text-muted); }
.stat-value { font-size: 22px; font-weight: 650; margin-top: 6px; }
.stat-value.small { font-size: 14px; font-weight: 600; }
.stat-note { font-size: 10.5px; margin-top: 4px; }
.stat-note.ok { color: var(--el-color-success); }
.stat-note.warn { color: var(--el-color-warning); }
.two-col { display: grid; grid-template-columns: 1.25fr 1fr; gap: 12px; }
.two-col > * { min-width: 0; }
.search-row { display: flex; gap: 8px; }
.fact { font-size: 12px; margin: 10px 0; padding: 8px 10px; border-radius: 8px; }
.fact.ok { background: var(--el-color-success-light-9); color: var(--el-color-success); }
.fact.warn { background: var(--el-color-warning-light-9); color: var(--el-color-warning); }
.hit { border-top: 1px dashed var(--cb-border); padding: 10px 0; }
.hit-head { display: flex; justify-content: space-between; font-size: 12px; font-weight: 600; }
.hit-score { color: var(--cb-text-muted); font-size: 10.5px; }
.hit-text { font-size: 12px; color: var(--cb-text-secondary); line-height: 1.65; margin-top: 4px; }
.chunk { border-bottom: 1px dashed var(--cb-border); padding: 10px 0; }
.chunk-head { font-size: 10.5px; color: var(--cb-text-muted); margin-bottom: 4px; }
.chunk-text { font-size: 12px; line-height: 1.7; white-space: pre-wrap; }
</style>
