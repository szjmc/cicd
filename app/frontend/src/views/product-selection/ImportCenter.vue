<template>
  <div class="cb-page">
    <PageHeader
      title="选品数据导入"
      description="CSV / XLSX 导入周维度商品事实：按「档案 + 周起始日」去重覆盖，缺失的成本/退款/费用保持空值，不会被当作 0。每次导入都会登记来源记录以便追溯。"
    >
      <template #actions>
        <el-button size="small" @click="loadProfiles">刷新档案</el-button>
        <el-button size="small" @click="downloadTemplate">下载模板</el-button>
      </template>
    </PageHeader>

    <el-alert type="info" :closable="false" show-icon style="margin-bottom: 12px">
      <template #title>
        列名支持中文或英文别名（商品键/SKU、商品名、周起始日、销量、销售额、毛利、竞争指数、趋势分、币种）。缺少「商品键」或「周起始日」时导入会被拒绝。
      </template>
    </el-alert>

    <div class="cb-grid cols-2">
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">选择档案与文件</h3></div>
        <div class="cb-card-body">
          <el-form label-position="top">
            <el-form-item label="选品档案">
              <el-select v-model="profileId" filterable style="width: 100%" placeholder="选择要写入的选品档案">
                <el-option v-for="p in profiles" :key="p.id"
                           :label="`${p.name}${p.category ? ' · ' + p.category : ''}`" :value="p.id" />
              </el-select>
            </el-form-item>
            <el-form-item label="来源类型">
              <el-select v-model="sourceType" style="width: 100%">
                <el-option label="INTERNAL 内部" value="INTERNAL" />
                <el-option label="PAID_EXTERNAL 付费外部" value="PAID_EXTERNAL" />
                <el-option label="OPEN_PUBLIC 公开" value="OPEN_PUBLIC" />
                <el-option label="MOCK 模拟" value="MOCK" />
              </el-select>
            </el-form-item>
            <el-form-item label="数据文件（.csv / .xlsx）">
              <input ref="fileInput" type="file" accept=".csv,.xlsx,.xls" @change="onFile" />
            </el-form-item>
          </el-form>
          <div style="display: flex; gap: 8px; flex-wrap: wrap">
            <el-button :loading="previewing" :disabled="!canRun" @click="runPreview">预检</el-button>
            <el-button type="primary" :loading="importing" :disabled="!canRun" @click="runImport">执行导入</el-button>
          </div>
          <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon style="margin-top: 10px" />
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">导入结果</h3></div>
        <div class="cb-card-body">
          <template v-if="lastResult">
            <div class="cb-grid cols-3" style="margin-bottom: 10px">
              <StatTile label="有效行" :value="lastResult.imported_rows ?? 0" hint="已写入" />
              <StatTile label="错误行" :value="lastResult.error_rows ?? 0" hint="已跳过并列出" />
              <StatTile label="周事实" :value="(lastResult.facts_created ?? 0) + (lastResult.facts_updated ?? 0)"
                        hint="新建 + 覆盖" />
            </div>
            <div class="cb-hint info" style="margin-bottom: 10px">{{ lastResult.notice }}</div>
            <el-table v-if="lastResult.errors && lastResult.errors.length" :data="lastResult.errors"
                      size="small" max-height="220">
              <el-table-column prop="row_no" label="行号" width="80" />
              <el-table-column label="问题" min-width="220">
                <template #default="{ row }">{{ (row.errors || []).join('；') }}</template>
              </el-table-column>
            </el-table>
          </template>
          <el-empty v-else description="尚未执行导入" />
        </div>
      </section>
    </div>

    <section v-if="preview" class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head">
        <h3 class="cb-card-title">预检结果</h3>
        <span class="cb-muted">预检不写库</span>
      </div>
      <div class="cb-card-body">
        <div class="cb-hint info" style="margin-bottom: 10px">
          总行数 {{ preview.total_rows }} · 有效 {{ preview.valid_rows }} · 错误 {{ preview.error_rows }}
          · {{ preview.notice }}
        </div>
        <div style="margin-bottom: 10px">
          <b>列映射</b>：<span class="cb-muted">{{ JSON.stringify(preview.column_mapping) }}</span>
        </div>
        <el-table :data="preview.sample" size="small" max-height="260">
          <el-table-column prop="product_key" label="商品键" min-width="140" />
          <el-table-column prop="product_name" label="商品名" min-width="140" />
          <el-table-column prop="week_start" label="周起始日" width="120" />
          <el-table-column prop="net_sales_qty" label="销量" width="90" align="right" />
          <el-table-column prop="net_revenue" label="销售额" width="110" align="right" />
          <el-table-column prop="gross_profit" label="毛利" width="110" align="right">
            <template #default="{ row }">
              <span v-if="row.gross_profit !== null && row.gross_profit !== undefined">{{ row.gross_profit }}</span>
              <span v-else class="cb-muted">未知</span>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <section v-if="profileId" class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head">
        <h3 class="cb-card-title">周维度事实与来源登记</h3>
        <el-button size="small" @click="loadSummary" :loading="loadingSummary">刷新</el-button>
      </div>
      <div class="cb-card-body">
        <div v-if="summary" class="cb-hint info" style="margin-bottom: 10px">{{ summary.notice }}</div>
        <el-table v-if="summary" :data="summary.facts" size="small" max-height="300">
          <el-table-column prop="week_start" label="周起始日" width="130" />
          <el-table-column prop="net_sales_qty" label="销量" width="90" align="right" />
          <el-table-column prop="net_revenue" label="销售额" width="120" align="right" />
          <el-table-column prop="gross_profit" label="毛利" width="120" align="right">
            <template #default="{ row }">
              <span v-if="row.gross_profit !== null && row.gross_profit !== undefined">{{ row.gross_profit }}</span>
              <span v-else class="cb-muted">未知</span>
            </template>
          </el-table-column>
          <el-table-column prop="competition_index" label="竞争指数" width="110" align="right" />
          <el-table-column prop="trend_score" label="趋势分" width="100" align="right" />
          <el-table-column prop="data_source" label="来源" width="100" />
        </el-table>
        <el-table v-if="summary && summary.sources.length" :data="summary.sources" size="small"
                  max-height="200" style="margin-top: 12px">
          <el-table-column prop="source_name" label="来源文件" min-width="180" />
          <el-table-column prop="source_type" label="类型" width="130" />
          <el-table-column prop="reference" label="引用" min-width="140" />
          <el-table-column label="行数" width="90" align="right">
            <template #default="{ row }">{{ row.payload?.valid ?? '—' }}</template>
          </el-table-column>
        </el-table>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatTile from '@/components/StatTile.vue'
import { selectionApi } from '@/api'

const profiles = ref<any[]>([])
const profileId = ref<number | null>(null)
const sourceType = ref('INTERNAL')
const fileInput = ref<HTMLInputElement | null>(null)
const selectedFile = ref<File | null>(null)
const preview = ref<any>(null)
const lastResult = ref<any>(null)
const summary = ref<any>(null)
const error = ref('')
const previewing = ref(false)
const importing = ref(false)
const loadingSummary = ref(false)

const canRun = computed(() => !!profileId.value && !!selectedFile.value)

async function loadProfiles() {
  try {
    const res: any = await selectionApi.profiles()
    profiles.value = res?.data || res || []
    if (!profileId.value && profiles.value.length) profileId.value = profiles.value[0].id
  } catch (e: any) {
    error.value = e?.message || '加载档案失败'
  }
}

function onFile(e: Event) {
  const input = e.target as HTMLInputElement
  selectedFile.value = input.files?.[0] || null
  preview.value = null
}

async function runPreview() {
  if (!canRun.value) return
  error.value = ''
  previewing.value = true
  try {
    const res: any = await selectionApi.previewImport(profileId.value!, selectedFile.value!)
    preview.value = res?.data ?? res
  } catch (e: any) {
    error.value = e?.message || '预检失败'
    preview.value = null
  } finally {
    previewing.value = false
  }
}

async function runImport() {
  if (!canRun.value) return
  error.value = ''
  importing.value = true
  try {
    const res: any = await selectionApi.runImport(profileId.value!, selectedFile.value!, sourceType.value)
    lastResult.value = res?.data ?? res
    ElMessage.success(`导入完成：写入 ${lastResult.value.imported_rows} 行`)
    await loadSummary()
  } catch (e: any) {
    error.value = e?.message || '导入失败'
  } finally {
    importing.value = false
  }
}

async function loadSummary() {
  if (!profileId.value) return
  loadingSummary.value = true
  try {
    const res: any = await selectionApi.importSummary(profileId.value)
    summary.value = res?.data ?? res
  } catch {
    summary.value = null
  } finally {
    loadingSummary.value = false
  }
}

async function downloadTemplate() {
  try {
    const { fileDownload } = await import('@/api')
    await fileDownload('/product-selection/imports/template?format=csv', '选品数据导入模板.csv')
  } catch (e: any) {
    ElMessage.error(e?.message || '模板下载失败')
  }
}

onMounted(async () => {
  await loadProfiles()
  await loadSummary()
})
</script>
