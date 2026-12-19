<template>
  <div class="cb-page">
    <PageHeader title="文件导入"
      description="上传 → 安全检查 → 解析 → 字段识别 → 映射 → 预览 → 校验 → 查重 → 确认 → 入库 → 报告。支持多 Sheet、多编码 CSV、JSON、大文件分批、映射模板、错误行下载、部分成功与失败重试；批次可追溯。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/datahub/imports</el-tag>
        <el-tag size="small" type="warning">未知值留空，绝不填 0</el-tag>
      </template>
      <template #actions>
        <el-dropdown size="small" trigger="click" @command="downloadTemplate">
          <el-button size="small" type="primary" plain>下载导入模板<el-icon class="el-icon--right"><ArrowDown /></el-icon></el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="xlsx">Excel（含填写说明）</el-dropdown-item>
              <el-dropdown-item command="csv">CSV（UTF-8-BOM）</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <el-button size="small" @click="showTemplate = true">模板说明</el-button>
        <el-button size="small" @click="loadList">刷新</el-button>
      </template>
    </PageHeader>

    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">上传文件</h3>
        <span class="hint">xlsx / csv / json / pdf；单文件 ≤ 200MB</span></div>
      <div class="tpl-tip">
        没有现成文件？先
        <el-link type="primary" :underline="false" @click="downloadTemplate('xlsx')">下载 Excel 模板</el-link>
        或
        <el-link type="primary" :underline="false" @click="downloadTemplate('csv')">CSV 模板</el-link>，
        按表头填写后上传；模板内含 {{ tplMeta?.columns?.length || 13 }} 个标准字段，前 2 行是示例，可直接上传验证链路。
      </div>
      <div class="cb-card-body">
        <div class="up">
          <el-select v-model="upDataset" size="small" placeholder="选择目标数据集（决定进入哪个池）" style="width: 320px" filterable>
            <el-option v-for="d in datasets" :key="d.dataset_id" :label="`${d.code} · ${d.name}`" :value="d.dataset_id" />
          </el-select>
          <input v-permission="buttonPermissionCode('/data-hub/import', 'upload-file')" ref="fileInput" type="file" accept=".xlsx,.xls,.csv,.json,.pdf,.txt" @change="onFile" class="file" />
          <el-button v-if="auth.has(buttonPermissionCode('/data-hub/import', 'upload-file'))" v-permission="buttonPermissionCode('/data-hub/import', 'run-import')" size="small" type="primary" :loading="busy" :disabled="!file || !upDataset" @click="upload">上传并解析</el-button>
          <el-tag v-if="task?.duplicate_of_task_id" size="small" type="warning">
            同内容文件曾导入过（批次 #{{ task.duplicate_of_task_id }}），本次仍独立留档
          </el-tag>
        </div>

        <el-steps v-if="task" :active="stepIndex" simple class="steps">
          <el-step title="上传" />
          <el-step title="安全检查" />
          <el-step title="解析" />
          <el-step title="字段识别" />
          <el-step title="映射" />
          <el-step title="校验" />
          <el-step title="入库" />
          <el-step title="报告" />
        </el-steps>
      </div>
    </section>

    <section v-if="task" class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">批次 {{ task.batch_no }}</h3>
        <div class="filters">
          <StatusTag :status="task.status" />
          <span class="hint">{{ task.file_name }} · {{ task.encoding }} · {{ task.total_rows }} 行</span>
        </div>
      </div>
      <div class="cb-card-body">
        <el-alert v-if="safetyBlocked" type="error" :closable="false" title="安全检查未通过，已拒绝解析" :description="safetyMsg" />
        <div v-if="task.detected_headers?.sheets?.length" class="sheets">
          <div v-for="s in task.detected_headers.sheets" :key="s.sheet" class="sheet" :class="{ skipped: !s.has_title }">
            <b>{{ s.sheet }}</b> · {{ s.rows }} 行
            <span v-if="s.has_title" class="ok">主数据表</span><span v-else class="skip">仅统计，不混入</span>
          </div>
        </div>

        <h4 class="h4">字段映射（源列 → 标准字段，可保存为模板）</h4>
        <el-table :data="mapping" size="small" border>
          <el-table-column prop="source_field" label="源列" width="200" />
          <el-table-column label="标准字段" width="200">
            <template #default="{ row }">
              <el-select v-model="row.target_field" size="small" clearable placeholder="忽略该列" style="width: 100%">
                <el-option v-for="f in stdFields" :key="f.field" :label="`${f.label}（${f.field}）`" :value="f.field" />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="转换" width="130">
            <template #default="{ row }">
              <el-select v-model="row.transform" size="small" style="width: 100%">
                <el-option label="原样" value="none" /><el-option label="数值" value="number" />
                <el-option label="去空格" value="trim" /><el-option label="大写" value="upper" />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="必填" width="80">
            <template #default="{ row }"><el-checkbox v-model="row.required" /></template>
          </el-table-column>
          <el-table-column label="样例值" min-width="160">
            <template #default="{ row }">{{ sampleOf(row.source_field) }}</template>
          </el-table-column>
        </el-table>

        <div class="actions">
          <el-button v-permission="buttonPermissionCode('/data-hub/import', 'map-import')" size="small" @click="saveMapping(false)">保存映射</el-button>
          <el-button v-permission="buttonPermissionCode('/data-hub/import', 'map-import')" size="small" @click="saveMapping(true)">保存为模板</el-button>
          <el-button v-permission="buttonPermissionCode('/data-hub/import', 'run-import')" size="small" type="primary" :loading="busy" @click="validate">校验</el-button>
          <el-button v-permission="buttonPermissionCode('/data-hub/import', 'run-import')" size="small" type="success" :loading="busy" :disabled="!['VALIDATED','PARTIAL','MAPPED','PARSED'].includes(task.status)" @click="commit">确认入库</el-button>
          <el-button v-permission="buttonPermissionCode('/data-hub/import', 'run-import')" v-if="task.failed_rows" size="small" :loading="busy" @click="retry">失败重试</el-button>
          <a v-if="task.failed_rows" :href="csvUrl" class="dl" target="_blank">下载错误行 CSV</a>
        </div>

        <div v-if="validation" class="val">
          <el-tag size="small" type="success">通过 {{ validation.ok_rows }} 行</el-tag>
          <el-tag size="small" type="danger">错误 {{ validation.error_rows }} 行</el-tag>
          <el-tag size="small" type="warning">警告 {{ validation.warnings }} 行</el-tag>
          <el-tag size="small" type="info">批内重复 {{ validation.duplicates?.length || 0 }} 行（保留原始记录）</el-tag>
        </div>

        <div v-if="detail?.errors?.length" class="errs">
          <h4 class="h4">错误与警告明细（前 200 条）</h4>
          <el-table :data="detail.errors" size="small" border max-height="260">
            <el-table-column prop="row_no" label="行" width="60" />
            <el-table-column prop="column" label="列" width="120" />
            <el-table-column prop="error_code" label="错误码" width="170" />
            <el-table-column label="级别" width="80">
              <template #default="{ row }">
                <el-tag size="small" :type="row.severity === 'ERROR' ? 'danger' : 'warning'">{{ row.severity }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="message" label="说明" min-width="240" />
          </el-table>
        </div>

        <div v-if="report" class="report">
          <h4 class="h4">导入报告</h4>
          <div class="rep-grid">
            <div><span>总行数</span><b>{{ report.rows_total }}</b></div>
            <div><span>成功</span><b>{{ report.rows_success }}</b></div>
            <div><span>失败</span><b>{{ report.rows_failed }}</b></div>
            <div><span>标准化记录</span><b>{{ report.std_created }}</b></div>
            <div><span>异常区</span><b>{{ report.exception_rows }}</b></div>
            <div><span>统一资产新建</span><b>{{ report.unified_created }}</b></div>
            <div><span>归并已有</span><b>{{ report.unified_updated }}</b></div>
            <div><span>数据集版本</span><b>v{{ report.dataset_version }}</b></div>
            <div><span>池 / 国家 / 平台</span><b>{{ report.pool }} / {{ report.country }} / {{ report.platform }}</b></div>
            <div><span>接入方式</span><b>{{ report.access_method }}</b></div>
            <div><span>质量分</span><b>{{ report.quality?.overall }}（{{ report.quality?.status }}）</b></div>
            <div><span>完成时间</span><b>{{ fmt(report.finished_at) }}</b></div>
          </div>
        </div>
      </div>
    </section>

    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">历史批次</h3></div>
      <div class="cb-card-body tight">
        <el-table :data="imports" size="small" border>
          <el-table-column prop="batch_no" label="批次" width="210" />
          <el-table-column prop="file_name" label="文件" min-width="200" />
          <el-table-column label="状态" width="100"><template #default="{ row }"><StatusTag :status="row.status" /></template></el-table-column>
          <el-table-column label="行数（成功/失败/重复）" width="180">
            <template #default="{ row }">{{ row.total_rows }}（{{ row.success_rows }}/{{ row.failed_rows }}/{{ row.duplicate_rows }}）</template>
          </el-table-column>
          <el-table-column prop="encoding" label="编码" width="100" />
          <el-table-column label="时间" width="140"><template #default="{ row }">{{ fmt(row.created_at) }}</template></el-table-column>
          <el-table-column label="操作" width="110">
            <template #default="{ row }">
              <el-button size="small" text @click="openTask(row.id)">查看</el-button>
              <a :href="`/api/v1/datahub/imports/${row.id}/errors.csv`" target="_blank" class="dl">错误行</a>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>
    <el-drawer v-model="showTemplate" title="导入模板说明" size="640px">
      <el-alert type="info" :closable="false" show-icon
        title="按模板填写即可导入：表头保留、价格未知留空（不要写 0）、条码 13 位需过校验位；说明/备注请另存工作表，不会被当成主数据。" />
      <el-table :data="tplMeta?.columns || []" size="small" border class="tpl-table">
        <el-table-column prop="name" label="模板列" width="110" />
        <el-table-column prop="field" label="标准字段" width="120" />
        <el-table-column prop="type" label="类型" width="90" />
        <el-table-column label="必填" width="70">
          <template #default="{ row }">
            <el-tag size="small" :type="row.required ? 'danger' : 'info'">{{ row.required ? '是' : '否' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="note" label="填写口径 / 校验规则" min-width="200" />
      </el-table>
      <div class="tpl-rules">
        <h4>导入规则</h4>
        <ul><li v-for="r in tplMeta?.rules || []" :key="r">{{ r }}</li></ul>
      </div>
    </el-drawer>

  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { ArrowDown } from '@element-plus/icons-vue'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import { datahubApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const datasets = ref<any[]>([])
const imports = ref<any[]>([])
const stdFields = ref<any[]>([])
const upDataset = ref<number | null>(null)
const file = ref<File | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)
const task = ref<any>(null)
const detail = ref<any>(null)
const mapping = ref<any[]>([])
const validation = ref<any>(null)
const report = ref<any>(null)
const busy = ref(false)
const showTemplate = ref(false)
const tplMeta = ref<any>(null)

async function downloadTemplate (format: 'xlsx' | 'csv' = 'xlsx') {
  try {
    const name = await datahubApi.downloadImportTemplate(format)
    ElMessage.success(`已下载 ${name}`)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '模板下载失败')
  }
}

const fmt = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 19) : '—')
const csvUrl = computed(() => (task.value ? `/api/v1/datahub/imports/${task.value.id}/errors.csv` : '#'))
const safetyBlocked = computed(() => !!task.value?.safety?.blocked)
const safetyMsg = computed(() => (task.value?.safety?.issues || []).map((i: any) => `${i.code}: ${i.message}`).join('；'))
const stepIndex = computed(() => {
  const s = task.value?.status
  return ({ STAGED: 1, PARSED: 4, MAPPED: 5, VALIDATED: 6, PARTIAL: 6, COMMITTED: 8, FAILED: 0 } as any)[s] ?? 2
})
const sampleOf = (field: string) => {
  const s = (task.value?.detected_headers?.sample || [])[0] || {}
  const v = s[field]
  return v === undefined || v === null ? '—' : String(v).slice(0, 40)
}

function onFile (e: Event) {
  const f = (e.target as HTMLInputElement).files?.[0] || null
  file.value = f
}

async function upload () {
  if (!file.value || !upDataset.value) return
  busy.value = true
  try {
    const t = await datahubApi.upload(file.value, { dataset_id: upDataset.value })
    task.value = t
    detail.value = await datahubApi.importTask(t.id)
    mapping.value = (t.detected_headers?.mapping || []).map((m: any) => ({ ...m }))
    validation.value = null
    report.value = t.report || null
    ElMessage.success(`已解析 ${t.total_rows} 行，编码 ${t.encoding}`)
    await loadList()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '上传失败')
  } finally { busy.value = false }
}

async function saveMapping (asTemplate: boolean) {
  if (!task.value) return
  await datahubApi.saveMapping(task.value.id, mapping.value, asTemplate)
  ElMessage.success(asTemplate ? '已保存为模板' : '映射已保存')
}
async function validate () {
  if (!task.value) return
  busy.value = true
  try {
    const r = await datahubApi.validate(task.value.id)
    validation.value = r
    task.value.status = r.status
    detail.value = await datahubApi.importTask(task.value.id)
    ElMessage.success(`校验完成：通过 ${r.ok_rows} / 错误 ${r.error_rows}`)
  } finally { busy.value = false }
}
async function commit () {
  if (!task.value) return
  busy.value = true
  try {
    const r = await datahubApi.commit(task.value.id)
    report.value = r.report
    task.value.status = r.status
    detail.value = await datahubApi.importTask(task.value.id)
    ElMessage.success('已入库，报告已生成')
    await loadList()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '入库失败')
  } finally { busy.value = false }
}
async function retry () {
  if (!task.value) return
  busy.value = true
  try {
    const r = await datahubApi.retry(task.value.id)
    report.value = r.report
    ElMessage.success('已重试并更新报告')
    detail.value = await datahubApi.importTask(task.value.id)
  } finally { busy.value = false }
}
async function openTask (id: number) {
  detail.value = await datahubApi.importTask(id)
  task.value = { ...detail.value, batch_no: detail.value.batch_no }
  mapping.value = (detail.value.mapping || []).map((m: any) => ({ ...m }))
  report.value = detail.value.report
  validation.value = detail.value.error_summary
    ? { ok_rows: detail.value.success_rows, error_rows: detail.value.failed_rows, warnings: 0, duplicates: [] }
    : null
}
async function loadList () {
  const [l, s] = await Promise.all([datahubApi.imports({ page_size: 30 }), datahubApi.standards()])
  imports.value = l.items || []
  stdFields.value = s.std_fields || []
}
onMounted(async () => {
  datahubApi.importTemplateMeta().then((m) => { tplMeta.value = m }).catch(() => {})
  const d = await datahubApi.datasets({ page_size: 100 })
  datasets.value = d.items || []
  if (datasets.value.length) upDataset.value = datasets.value[0].dataset_id
  await loadList()
})
</script>

<style scoped>
.tpl-tip { margin: 0 0 10px; padding: 8px 12px; border-radius: 8px; background: #f2f6fc;
  color: #5a6b82; font-size: 13px; line-height: 1.7; }
.tpl-table { margin-top: 12px; }
.tpl-rules { margin-top: 14px; font-size: 13px; color: #5a6b82; }
.tpl-rules h4 { margin: 0 0 6px; font-size: 13px; color: #1f2d3d; }
.tpl-rules ul { margin: 0; padding-left: 18px; line-height: 1.8; }
.up { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
.file { font-size: 12px; }
.steps { margin-top: 14px; }
.filters { display: flex; gap: 8px; align-items: center; }
.hint { font-size: 12px; color: #94a3b8; }
.h4 { font-size: 13px; margin: 16px 0 6px; }
.actions { display: flex; gap: 8px; align-items: center; margin: 10px 0; flex-wrap: wrap; }
.dl { font-size: 12px; color: #2563eb; text-decoration: none; }
.val { display: flex; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
.rep-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
.rep-grid > div { border: 1px solid #eef1f4; border-radius: 6px; padding: 8px 10px; }
.rep-grid span { display: block; font-size: 11px; color: #94a3b8; }
.rep-grid b { font-size: 13px; color: #1f2d3d; }
.sheets { display: flex; gap: 10px; font-size: 12px; margin-bottom: 6px; flex-wrap: wrap; }
.sheet { border: 1px solid #eef1f4; border-radius: 6px; padding: 4px 8px; }
.sheet.skipped { opacity: 0.7; }
.sheet .ok { color: #059669; margin-left: 6px; }
.sheet .skip { color: #94a3b8; margin-left: 6px; }
</style>
