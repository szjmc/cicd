<template>
  <div class="cb-page">
    <PageHeader title="商品知识库" description="知识文档入库时写入向量（当前向量库适配器见右上角状态），召回结果用于生成回复草稿，最终事实仍以 PostgreSQL 为准。">
      <template #actions>
        <el-button v-permission="buttonPermissionCode('/customer-service/knowledge', 'manage-knowledge')" type="primary" @click="dialogVisible = true">新增知识</el-button>
      </template>
    </PageHeader>

    <div class="cb-grid cols-2">
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">知识文档</h3>
          <el-tag size="small" effect="plain">{{ docs.length }} 条</el-tag></div>
        <div class="cb-card-body tight">
          <el-table :data="docs" size="small" @row-click="(r:any)=>selected = r" highlight-current-row>
            <el-table-column prop="title" label="标题" min-width="150" show-overflow-tooltip />
            <el-table-column prop="doc_type" label="类型" width="90" />
            <el-table-column prop="product_id" label="商品" width="70" />
            <el-table-column prop="created_at" label="创建时间" width="160" />
          </el-table>
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">向量检索测试</h3></div>
        <div class="cb-card-body">
          <div style="display: flex; gap: 8px">
            <el-input v-model="query" placeholder="输入问题，如：退货政策是什么？" @keyup.enter="search" />
            <el-button type="primary" :loading="searching" @click="search">检索</el-button>
          </div>
          <div v-if="hits.length" class="hits" style="margin-top: 12px">
            <div v-for="h in hits" :key="h.id" class="hit">
              <div class="hit-head">
                <span class="hit-title">{{ h.title }}</span>
                <el-tag size="small" type="info">相关度 {{ (h.score * 100).toFixed(1) }}%</el-tag>
              </div>
              <div class="hit-text">{{ h.text }}</div>
            </div>
          </div>
          <EmptyState v-else title="尚未检索" description="输入关键词开始向量召回测试" />
        </div>
      </section>
    </div>

    <section v-if="selected" class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head"><h3 class="cb-card-title">{{ selected.title }}</h3>
        <el-tag size="small">{{ selected.doc_type }}</el-tag></div>
      <div class="cb-card-body"><div style="line-height: 1.8; font-size: 12.5px">{{ selected.content }}</div></div>
    </section>

    <el-dialog v-model="dialogVisible" title="新增知识文档" width="520px">
      <el-form label-position="top">
        <el-form-item label="标题"><el-input v-model="form.title" /></el-form-item>
        <el-form-item label="类型">
          <el-select v-model="form.doc_type" style="width: 100%">
            <el-option v-for="t in ['FAQ', 'PRODUCT', 'POLICY', 'MANUAL']" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
        <el-form-item label="关联商品 ID（可选）"><el-input-number v-model="form.product_id" :min="1" /></el-form-item>
        <el-form-item label="内容"><el-input v-model="form.content" type="textarea" :rows="5" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/customer-service/knowledge', 'manage-knowledge')" type="primary" :loading="saving" @click="save">保存并建立向量</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import EmptyState from '@/components/EmptyState.vue'
import { csApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const docs = ref<any[]>([])
const selected = ref<any>(null)
const query = ref('退货政策')
const hits = ref<any[]>([])
const searching = ref(false)
const dialogVisible = ref(false)
const saving = ref(false)
const form = reactive({ title: '', content: '', doc_type: 'FAQ', product_id: undefined as number | undefined })

async function load() {
  docs.value = await csApi.knowledge()
}
async function search() {
  if (!query.value.trim()) return
  searching.value = true
  try {
    const r: any = await csApi.searchKnowledge(query.value, 5)
    hits.value = r.hits || []
  } finally {
    searching.value = false
  }
}
async function save() {
  if (!form.title || !form.content) return ElMessage.warning('标题与内容必填')
  saving.value = true
  try {
    await csApi.addKnowledge({ ...form })
    ElMessage.success('已入库')
    dialogVisible.value = false
    form.title = ''
    form.content = ''
    await load()
  } finally {
    saving.value = false
  }
}
onMounted(async () => {
  await load()
  search()
})
</script>

<style scoped>
.hits { display: flex; flex-direction: column; gap: 8px; }
.hit { border: 1px solid var(--cb-border); border-radius: 6px; padding: 8px 10px; background: #fafbfc; }
.hit-head { display: flex; justify-content: space-between; gap: 8px; align-items: center; }
.hit-title { font-size: 12px; font-weight: 600; }
.hit-text { font-size: 11.5px; color: var(--cb-text-secondary); line-height: 1.65; margin-top: 4px; }
</style>
