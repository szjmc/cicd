<template>
  <div class="cb-page">
    <PageHeader title="内容创作工作台" description="选择商品 → 卖点提取 → Listing / 关键词 / 图片提示词 / 图片生成 → 合规初筛 → 人工审核。生成成功不等于已发布，也不等于合规通过。">
      <template #actions>
        <el-button @click="loadStatus">刷新服务状态</el-button>
      </template>
    </PageHeader>

    <div v-if="status" class="status-strip">
      <div class="st-item">
        <span class="cb-muted">LLM</span>
        <el-tag size="small" :type="status.llm?.is_mock ? 'warning' : 'success'">{{ status.llm?.provider }}</el-tag>
        <span class="cb-mono" style="font-size: 11px">{{ status.llm?.model }}</span>
        <span v-if="status.llm?.is_mock" class="cb-muted" style="font-size: 11px">（MOCK 适配器，非真实模型输出）</span>
      </div>
      <div class="st-item">
        <span class="cb-muted">ComfyUI</span>
        <el-tag size="small" :type="status.comfyui?.is_configured ? 'success' : 'info'">
          {{ status.comfyui?.is_configured ? '已连接' : '未配置' }}
        </el-tag>
        <span class="cb-muted" style="font-size: 11px">{{ status.comfyui?.message }}</span>
      </div>
    </div>

    <div class="cb-grid cols-2">
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">1. 选择商品</h3></div>
        <div class="cb-card-body">
          <el-select v-model="productId" filterable style="width: 100%" placeholder="选择商品" @change="resetOutputs">
            <el-option v-for="p in products" :key="p.id" :label="`${p.name} (#${p.id})`" :value="p.id" />
          </el-select>
          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 0 12px; margin-top: 12px">
            <el-form-item label="平台">
              <el-select v-model="platform" style="width: 100%">
                <el-option label="Amazon" value="AMAZON" /><el-option label="Shopee" value="SHOPEE" /><el-option label="TikTok" value="TIKTOK" />
              </el-select>
            </el-form-item>
            <el-form-item label="语言">
              <el-select v-model="language" style="width: 100%">
                <el-option label="English" value="en" /><el-option label="中文" value="zh" /><el-option label="日本語" value="ja" />
              </el-select>
            </el-form-item>
          </div>
          <div class="action-row">
            <el-button :disabled="!productId" :loading="busy.points" @click="salesPoints">提取卖点</el-button>
            <el-button type="primary" :disabled="!productId" :loading="busy.listing" @click="genListing">生成 Listing</el-button>
            <el-button :disabled="!productId" :loading="busy.keywords" @click="genKeywords">关键词</el-button>
          </div>
          <div class="action-row">
            <el-button :disabled="!productId" :loading="busy.prompt" @click="genPrompt">图片提示词</el-button>
            <el-button type="primary" plain :disabled="!productId" :loading="busy.image" @click="genImage">生成主图</el-button>
            <el-button :disabled="!productId" :loading="busy.video" @click="genVideo">生成视频</el-button>
          </div>
          <div style="margin-top: 12px">
            <div class="cb-muted" style="margin-bottom: 6px">多语言批量生成（一次生成多个市场版本）</div>
            <el-select v-model="multiLanguages" multiple collapse-tags style="width: 100%"
                       placeholder="选择要生成的语言，可按市场选择">
              <el-option v-for="(name, code) in languageOptions" :key="code" :label="name" :value="code" />
            </el-select>
            <el-button type="primary" plain style="margin-top: 8px" :disabled="!productId || !multiLanguages.length"
                       :loading="busy.multi" @click="genMultiLanguage">
              批量生成多语言 Listing
            </el-button>
          </div>
          <div class="cb-hint" style="margin-top: 12px">
            ComfyUI 未配置时，图片生成使用本地占位渲染（PLACEHOLDER），文件真实存在但不是 AI 生图结果；
            视频生成需要已启用的 VIDEO 工作流，没有占位降级 —— 不会产出假视频。
          </div>
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">2. 结果</h3>
          <el-tag v-if="outputs.taskId" size="small" effect="plain">Task #{{ outputs.taskId }}</el-tag></div>
        <div class="cb-card-body">
          <el-tabs v-model="resultTab">
            <el-tab-pane label="Listing" name="listing">
              <template v-if="outputs.listing">
                <div class="cb-hint info" style="margin-bottom: 8px">生成成功 ≠ 已发布 ≠ 合规通过</div>
                <pre class="cb-pre">{{ outputs.listing.content }}</pre>
                <div v-if="outputs.listing.compliance_issues?.length" style="margin-top: 8px">
                  <el-alert v-for="(i2, i) in outputs.listing.compliance_issues" :key="i" :title="i2.message" type="warning" :closable="false" show-icon style="margin-bottom: 4px" />
                </div>
              </template>
              <EmptyState v-else title="尚未生成 Listing" description="点击左侧「生成 Listing」" />
            </el-tab-pane>
            <el-tab-pane label="多语言" name="multi">
              <template v-if="outputs.multi">
                <div class="cb-hint info" style="margin-bottom: 8px">
                  成功 {{ outputs.multi.succeeded }} 种 / 失败 {{ outputs.multi.failed }} 种。
                  {{ outputs.multi.notice }}
                </div>
                <el-table :data="outputs.multi.results" size="small">
                  <el-table-column prop="language_name" label="语言" width="110" />
                  <el-table-column prop="title" label="标题" min-width="180" show-overflow-tooltip />
                  <el-table-column label="合规" width="90" align="center">
                    <template #default="{ row }">
                      <el-tag v-if="row.status !== 'SUCCESS'" size="small" type="danger">失败</el-tag>
                      <el-tag v-else-if="row.compliance_passed" size="small" type="success">通过</el-tag>
                      <el-tag v-else size="small" type="warning">{{ row.compliance_issues?.length || 0 }} 项</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column prop="task_id" label="任务" width="80" align="right" />
                </el-table>
              </template>
              <EmptyState v-else title="尚未生成多语言文案" description="选择语言后点击「批量生成多语言 Listing」" />
            </el-tab-pane>
            <el-tab-pane label="卖点 / 关键词" name="points">
              <template v-if="outputs.points?.length || outputs.keywords?.length">
                <div v-if="outputs.points?.length" style="margin-bottom: 12px">
                  <div class="cb-muted" style="margin-bottom: 4px">商品卖点</div>
                  <ul class="points"><li v-for="(p, i) in outputs.points" :key="i">{{ p }}</li></ul>
                </div>
                <div v-if="outputs.keywords?.length">
                  <div class="cb-muted" style="margin-bottom: 6px">关键词</div>
                  <div style="display: flex; gap: 6px; flex-wrap: wrap">
                    <el-tag v-for="k in outputs.keywords" :key="k" size="small" type="info">{{ k }}</el-tag>
                  </div>
                </div>
              </template>
              <EmptyState v-else title="尚未提取" description="点击「提取卖点」或「关键词」" />
            </el-tab-pane>
            <el-tab-pane label="图片 / 视频" name="media">
              <template v-if="outputs.image">
                <div class="img-wrap">
                  <FileImage :path="outputs.image.file_path" :url="outputs.image.file_url" alt="generated" class="gen-img" />
                </div>
                <dl class="cb-kv" style="margin-top: 10px">
                  <dt>文件路径</dt><dd class="cb-mono">{{ outputs.image.file_path }}</dd>
                  <dt>文件存在</dt><dd>{{ outputs.image.file_exists ? '是（已校验）' : '否' }}</dd>
                  <dt>渲染模式</dt><dd>{{ outputs.image.mode }}（{{ outputs.image.provider }}）</dd>
                  <dt>校验和</dt><dd class="cb-mono" style="font-size: 10.5px">{{ outputs.image.checksum }}</dd>
                </dl>
                <div v-if="outputs.image.notice" class="cb-hint" style="margin-top: 8px">{{ outputs.image.notice }}</div>
              </template>
              <template v-else-if="outputs.video">
                <div class="cb-hint danger">{{ outputs.video.notice }}</div>
                <pre class="cb-pre" style="margin-top: 8px">{{ JSON.stringify(outputs.video, null, 2) }}</pre>
              </template>
              <EmptyState v-else title="尚未生成媒体" description="点击「生成主图」或「生成视频」" />
            </el-tab-pane>
          </el-tabs>

          <div v-if="outputs.taskId" class="review-row">
            <el-select v-model="reviewDecision" size="small" style="width: 130px">
              <el-option label="审核通过" value="APPROVED" /><el-option label="审核驳回" value="REJECTED" />
            </el-select>
            <el-button size="small" @click="compliance">合规初筛</el-button>
            <el-button size="small" type="primary" @click="review">提交人工审核</el-button>
          </div>
          <div v-if="complianceResult" class="cb-hint" :class="complianceResult.status === 'PASSED' ? 'info' : 'danger'" style="margin-top: 10px">
            {{ complianceResult.status === 'PASSED' ? '规则初筛未发现风险项' : `发现 ${complianceResult.issues.length} 项风险` }}：{{ complianceResult.note }}
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import EmptyState from '@/components/EmptyState.vue'
import FileImage from '@/components/FileImage.vue'
import { commerceApi, contentApi } from '@/api'

const products = ref<any[]>([])
const productId = ref<number | undefined>()
const platform = ref('AMAZON')
const language = ref('en')
const multiLanguages = ref<string[]>([])
const languageOptions = ref<Record<string, string>>({ zh: '中文', en: 'English', 'zh-TW': '繁體中文', ja: '日本語', de: 'Deutsch', fr: 'Français', es: 'Español', it: 'Italiano' })
const resultTab = ref('listing')
const status = ref<any>(null)
const reviewDecision = ref('APPROVED')
const complianceResult = ref<any>(null)

const outputs = reactive<any>({ taskId: null, listing: null, multi: null, points: [], keywords: [], image: null, video: null, prompt: null })
const busy = reactive({ points: false, listing: false, multi: false, keywords: false, prompt: false, image: false, video: false })

function resetOutputs() {
  Object.assign(outputs, { taskId: null, listing: null, multi: null, points: [], keywords: [], image: null, video: null, prompt: null })
  complianceResult.value = null
}

async function salesPoints() {
  busy.points = true
  try {
    const r = await contentApi.salesPoints(productId.value!)
    outputs.points = r.sales_points
    resultTab.value = 'points'
    if (r.is_mock) ElMessage.warning(r.notice)
  } finally {
    busy.points = false
  }
}

async function genListing() {
  busy.listing = true
  try {
    const r = await contentApi.listing({ product_id: productId.value, platform_code: platform.value, language: language.value })
    outputs.listing = r
    outputs.taskId = r.task_id
    resultTab.value = 'listing'
  } finally {
    busy.listing = false
  }
}

async function genMultiLanguage() {
  if (!productId.value || !multiLanguages.value.length) return
  busy.multi = true
  try {
    const r: any = await contentApi.listingMultiLanguage({
      product_id: productId.value,
      platform_code: platform.value,
      languages: multiLanguages.value
    })
    outputs.multi = r?.data ?? r
    resultTab.value = 'multi'
  } finally {
    busy.multi = false
  }
}

async function genKeywords() {
  busy.keywords = true
  try {
    const r = await contentApi.keywords(productId.value!)
    outputs.keywords = r.keywords
    resultTab.value = 'points'
  } finally {
    busy.keywords = false
  }
}

async function genPrompt() {
  busy.prompt = true
  try {
    const r = await contentApi.imagePrompt(productId.value!)
    outputs.prompt = r.prompt
    ElMessage.success('提示词已生成')
  } finally {
    busy.prompt = false
  }
}

async function genImage() {
  busy.image = true
  try {
    const r = await contentApi.image({ product_id: productId.value, prompt: outputs.prompt || undefined })
    outputs.image = r
    outputs.taskId = r.task_id
    resultTab.value = 'media'
  } finally {
    busy.image = false
  }
}

async function genVideo() {
  busy.video = true
  try {
    const r = await contentApi.video(productId.value!)
    outputs.video = r
    outputs.taskId = r.task_id
    resultTab.value = 'media'
    if (r.notice) ElMessage.warning(r.notice)
  } finally {
    busy.video = false
  }
}

async function compliance() {
  complianceResult.value = await contentApi.compliance(outputs.taskId)
}

async function review() {
  await contentApi.review(outputs.taskId, reviewDecision.value, '')
  ElMessage.success('人工审核已记录（不代表已发布）')
}

async function loadStatus() {
  status.value = await contentApi.status()
}

onMounted(async () => {
  const ps = await commerceApi.products({ page: 1, page_size: 50 })
  products.value = ps.items
  if (products.value.length) productId.value = products.value[0].id
  await loadStatus()
})
</script>

<style scoped>
.status-strip {
  display: flex; gap: 24px; flex-wrap: wrap; background: #fff; border: 1px solid var(--cb-border);
  border-radius: 8px; padding: 10px 14px; margin-bottom: 12px;
}
.st-item { display: flex; gap: 8px; align-items: center; font-size: 12px; }
.action-row { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
.points { margin: 0; padding-left: 18px; font-size: 12.5px; line-height: 1.9; }
.img-wrap { border: 1px solid var(--cb-border); border-radius: 8px; overflow: hidden; background: #fafbfc; }
.gen-img { width: 100%; display: block; }
:deep(.gen-img img) { max-width: 320px; }
.review-row { display: flex; gap: 8px; margin-top: 14px; border-top: 1px dashed var(--cb-border); padding-top: 12px; }
</style>
