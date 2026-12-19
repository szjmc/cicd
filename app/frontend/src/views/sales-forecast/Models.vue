<template>
  <div class="cb-page">
    <PageHeader title="预测模型管理" description="模型启用不代表可执行：缺少依赖（Prophet/LightGBM/XGBoost）的模型会显示「依赖缺失」，执行时显式报错而不是返回伪造结果。">
      <template #actions>
        <el-button @click="load">刷新</el-button>
        <el-button v-permission="buttonPermissionCode('/sales-forecast', 'manage-forecast-models')" type="primary" @click="dialogVisible = true">注册模型</el-button>
      </template>
    </PageHeader>

    <div class="cb-hint info" style="margin-bottom: 12px">
      当前环境可执行：移动平均、指数平滑、Croston 间歇需求。其余模型需安装对应依赖并按适配器实现接入。
    </div>

    <section class="cb-card">
      <div class="cb-card-body tight">
        <el-table :data="models" size="small">
          <el-table-column prop="code" label="编码" width="110" />
          <el-table-column prop="name" label="名称" min-width="180" />
          <el-table-column prop="model_type" label="类型" width="150" />
          <el-table-column prop="version" label="版本" width="90" />
          <el-table-column label="配置" min-width="160">
            <template #default="{ row }">
              <span class="cb-mono">{{ JSON.stringify(row.config || {}) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="可执行" width="110" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="row.executable ? 'success' : 'warning'">{{ row.executable ? '可执行' : '依赖缺失' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="启用" width="90" align="center">
            <template #default="{ row }">
              <el-switch v-permission="buttonPermissionCode('/sales-forecast', 'manage-forecast-models')" :model-value="row.is_enabled" @change="(v:boolean)=>toggle(row, v)" />
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <el-dialog v-model="dialogVisible" title="注册预测模型" width="500px">
      <el-form label-position="top">
        <el-form-item label="编码"><el-input v-model="form.code" placeholder="MA_21" /></el-form-item>
        <el-form-item label="名称"><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="模型类型">
          <el-select v-model="form.model_type" style="width: 100%">
            <el-option v-for="t in ['MOVING_AVERAGE', 'EXP_SMOOTHING', 'CROSTON', 'PROPHET', 'LIGHTGBM', 'XGBOOST']" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
        <el-form-item label="配置 JSON"><el-input v-model="configText" type="textarea" :rows="3" placeholder='{"window": 21}' /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/sales-forecast', 'manage-forecast-models')" type="primary" @click="create">注册</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { forecastApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const models = ref<any[]>([])
const dialogVisible = ref(false)
const configText = ref('{"window": 21}')
const form = reactive({ code: '', name: '', model_type: 'MOVING_AVERAGE', version: '1.0.0' })

async function load() {
  models.value = await forecastApi.models()
}

async function toggle(row: any, v: boolean) {
  const r = await forecastApi.toggleModel(row.id, v)
  ElMessage.success(`${r.code} 已${v ? '启用' : '停用'}${v && !r.executable ? '（依赖缺失，仍不可执行）' : ''}`)
  await load()
}

async function create() {
  if (!form.code || !form.name) return ElMessage.warning('编码与名称必填')
  let config = {}
  try {
    config = JSON.parse(configText.value || '{}')
  } catch {
    return ElMessage.error('配置 JSON 格式错误')
  }
  await forecastApi.createModel({ ...form, config })
  ElMessage.success('已注册')
  dialogVisible.value = false
  await load()
}

onMounted(load)
</script>
