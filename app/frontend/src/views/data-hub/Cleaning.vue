<template>
  <div class="cb-page">
    <PageHeader title="数据清洗与四层流水线"
      description="Raw（原始，只追加）→ Standardized（标准化）→ Unified（统一资产）→ Application（业务调用）。清洗失败的行进入异常区并保留原始值，人工修正后可重跑；原始层永远不被标准化结果覆盖。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/datahub/pipeline</el-tag>
        <el-tag size="small" type="warning">规则版本 {{ d.rule_version || 'dh-std-v1' }}</el-tag>
      </template>
      <template #actions>
        <el-button size="small" @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <div class="layers">
      <div v-for="(l, i) in d.layers || []" :key="l.layer" class="layer" :class="l.layer.toLowerCase()">
        <div class="lh"><span class="idx">{{ i + 1 }}</span>{{ l.label }}</div>
        <div class="lc">{{ l.count }}</div>
        <div class="ln">{{ l.note }}</div>
      </div>
    </div>

    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">异常区（{{ exceptions.length }} 条待处理）</h3>
        <span class="hint">修正后重跑会保留原始字段（std_fields.__original）</span>
      </div>
      <div class="cb-card-body tight">
        <el-table :data="exceptions" size="small" border>
          <el-table-column prop="id" label="#" width="70" />
          <el-table-column label="来源批次" width="100">
            <template #default="{ row }">#{{ row.import_task_id || '—' }}</template>
          </el-table-column>
          <el-table-column prop="row_no" label="行" width="60" />
          <el-table-column label="接入方式" width="120">
            <template #default="{ row }"><el-tag size="small" type="info">{{ row.access_method }}</el-tag></template>
          </el-table-column>
          <el-table-column label="失败原因" min-width="240">
            <template #default="{ row }"><span class="err">{{ row.error_reason || '—' }}</span></template>
          </el-table-column>
          <el-table-column label="已解析出的字段" min-width="240">
            <template #default="{ row }"><span class="mono">{{ JSON.stringify(row.std_fields) }}</span></template>
          </el-table-column>
          <el-table-column label="操作" width="100">
            <template #default="{ row }">
              <el-button v-permission="buttonPermissionCode('/data-hub/cleaning', 'fix-quality')" size="small" text @click="openFix(row)">修正</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <el-dialog v-model="dlg" title="人工修正并重跑" width="560px">
      <el-alert type="info" :closable="false" show-icon
        title="原始值不会被覆盖" description="修正只写入标准化层的新值，原值保存在 std_fields.__original；重跑通过后再挂到统一资产。" />
      <el-form label-width="90px" size="small" class="f">
        <el-form-item label="标题"><el-input v-model="patch.title" /></el-form-item>
        <el-form-item label="品牌"><el-input v-model="patch.brand" /></el-form-item>
        <el-form-item label="GTIN"><el-input v-model="patch.gtin" /></el-form-item>
        <el-form-item label="价格"><el-input-number v-model="patch.price" :min="0" :precision="2" /></el-form-item>
        <el-form-item label="币种"><el-input v-model="patch.currency" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlg = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/data-hub/cleaning', 'fix-quality')" size="small" type="primary" :loading="busy" @click="fix">修正并重跑</el-button>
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

const d = ref<any>({})
const exceptions = ref<any[]>([])
const cur = ref<any>(null)
const dlg = ref(false)
const busy = ref(false)
const patch = reactive<any>({ title: '', brand: '', gtin: '', price: 0, currency: 'CNY' })

async function load () {
  d.value = await datahubApi.pipeline()
  exceptions.value = await datahubApi.exceptions()
}
function openFix (row: any) {
  cur.value = row
  const f = row.std_fields || {}
  patch.title = f.title || ''
  patch.brand = f.brand || ''
  patch.gtin = f.gtin || ''
  patch.price = Number(f.price && f.price > 0 ? f.price : 0)
  patch.currency = f.currency || 'CNY'
  dlg.value = true
}
async function fix () {
  if (!cur.value) return
  busy.value = true
  try {
    const r = await datahubApi.fixException(cur.value.id, { ...patch })
    ElMessage.success(`重跑完成：${r.status}，统一资产 #${r.unified_product_id}`)
    dlg.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '修正失败')
  } finally { busy.value = false }
}
onMounted(load)
</script>

<style scoped>
.layers { display: grid; grid-template-columns: repeat(5, 1fr); gap: 10px; margin-bottom: 14px; }
.layer { background: #fff; border: 1px solid #e6e8eb; border-radius: 8px; padding: 10px 12px; }
.layer.raw { border-top: 3px solid #64748b; }
.layer.standardized { border-top: 3px solid #2563eb; }
.layer.exception { border-top: 3px solid #dc2626; }
.layer.unified { border-top: 3px solid #059669; }
.layer.application { border-top: 3px solid #7c3aed; }
.lh { font-size: 12px; color: #475569; display: flex; gap: 6px; align-items: center; }
.lh .idx { width: 16px; height: 16px; border-radius: 50%; background: #eef2f7; text-align: center; font-size: 10px; line-height: 16px; }
.lc { font-size: 22px; font-weight: 600; margin: 4px 0; }
.ln { font-size: 11px; color: #94a3b8; }
.hint { font-size: 12px; color: #94a3b8; }
.mono { font-family: ui-monospace, monospace; font-size: 11px; color: #475569; }
.err { color: #b91c1c; font-size: 12px; }
.f { margin-top: 12px; }
</style>
