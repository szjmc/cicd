<template>
  <div class="cb-page">
    <PageHeader title="合规与人工审核" description="内容合规为规则引擎初筛（平台禁用词、第三方商标风险），不替代人工审核与法律评估。审核通过仅代表内容可用，不代表已在平台发布。">
      <template #actions><el-button @click="load" :loading="loading">刷新</el-button></template>
    </PageHeader>

    <div class="cb-grid cols-2">
      <section class="cb-card cb-span">
        <div class="cb-card-head"><h3 class="cb-card-title">内容任务</h3>
          <el-tag size="small" effect="plain">{{ tasks.length }}</el-tag></div>
        <div class="cb-card-body tight">
          <el-table :data="tasks" size="small" highlight-current-row @row-click="selectTask">
            <el-table-column prop="id" label="#" width="48" />
            <el-table-column prop="task_type" label="类型" width="110" />
            <el-table-column prop="platform_code" label="平台" width="88" />
            <el-table-column label="模型" min-width="100" show-overflow-tooltip>
              <template #default="{ row }">{{ row.model_name || '—' }}</template>
            </el-table-column>
            <el-table-column label="状态" width="92">
              <template #default="{ row }"><StatusTag :status="row.status" /></template>
            </el-table-column>
            <el-table-column label="操作" width="120" align="right">
              <template #default="{ row }">
                <el-button v-permission="buttonPermissionCode('/content-generation/reviews', 'review-content')" size="small" text @click.stop="runCompliance(row)">合规检查</el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </section>

      <section class="cb-card cb-span">
        <div class="cb-card-head"><h3 class="cb-card-title">审核记录</h3></div>
        <div class="cb-card-body tight">
          <el-table :data="reviews" size="small" max-height="300">
            <el-table-column prop="task_id" label="任务" width="70" />
            <el-table-column prop="review_type" label="类型" width="110" />
            <el-table-column prop="status" label="结果" width="110">
              <template #default="{ row }"><StatusTag :status="row.status" /></template>
            </el-table-column>
            <el-table-column label="问题" min-width="160">
              <template #default="{ row }">
                <span v-if="row.issues?.length" class="cb-muted">{{ row.issues.length }} 项</span>
                <span v-else class="cb-muted">—</span>
              </template>
            </el-table-column>
            <el-table-column prop="comment" label="意见" min-width="120" show-overflow-tooltip />
          </el-table>
        </div>
      </section>
    </div>

    <section v-if="selected" class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head"><h3 class="cb-card-title">任务 #{{ selected.id }} · {{ selected.task_type }}</h3>
        <div style="display: flex; gap: 8px; align-items: center">
          <el-select v-model="decision" size="small" style="width: 120px">
            <el-option label="通过" value="APPROVED" /><el-option label="驳回" value="REJECTED" />
          </el-select>
          <el-button v-permission="buttonPermissionCode('/content-generation/reviews', 'submit-content-review')" size="small" type="primary" @click="review">提交人工审核</el-button>
        </div>
      </div>
      <div class="cb-card-body">
        <dl class="cb-kv">
          <dt>商品 / SKU</dt><dd>{{ selected.product_id || '—' }} / {{ selected.sku_id || '—' }}</dd>
          <dt>平台 / 语言</dt><dd>{{ selected.platform_code }} / {{ selected.language }}</dd>
          <dt>提示词模板</dt><dd class="cb-mono">{{ selected.prompt_template || '—' }}</dd>
          <dt>错误信息</dt><dd>{{ selected.error_message || '—' }}</dd>
        </dl>
        <div v-if="lastCompliance" class="cb-hint" :class="lastCompliance.status === 'PASSED' ? 'info' : 'danger'" style="margin-top: 10px">
          <div>{{ lastCompliance.note }}</div>
          <ul v-if="lastCompliance.issues?.length" style="margin: 6px 0 0; padding-left: 18px">
            <li v-for="(i, idx) in lastCompliance.issues" :key="idx">{{ i.message }}</li>
          </ul>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import { contentApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const tasks = ref<any[]>([])
const reviews = ref<any[]>([])
const selected = ref<any>(null)
const lastCompliance = ref<any>(null)
const decision = ref('APPROVED')
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    const [t, r] = await Promise.all([contentApi.tasks(), contentApi.reviews()])
    tasks.value = t
    reviews.value = r
  } finally {
    loading.value = false
  }
}

async function selectTask(row: any) {
  selected.value = row
  lastCompliance.value = null
}

async function runCompliance(row: any) {
  lastCompliance.value = await contentApi.compliance(row.id)
  selected.value = row
  await load()
}

async function review() {
  if (!selected.value) return
  await contentApi.review(selected.value.id, decision.value, '')
  ElMessage.success('审核已记录')
  await load()
}

onMounted(load)
</script>
