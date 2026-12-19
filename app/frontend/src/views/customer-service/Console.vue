<template>
  <div class="cb-page">
    <PageHeader title="客服工作台" description="买家消息 → 意图识别 → 商品知识检索（RAG）→ 订单事实核验（PostgreSQL）→ AI 回复草稿 → 人工确认。草稿默认待确认，不会自动发送。">
      <template #actions>
        <el-button v-permission="buttonPermissionCode('/customer-service/console', 'use-customer-agent')" @click="ingestVisible = true">模拟买家消息</el-button>
        <el-button @click="loadAll" :loading="loading">刷新</el-button>
      </template>
    </PageHeader>

    <div class="cs-layout">
      <section class="cb-card conv-panel">
        <div class="cb-card-head">
          <h3 class="cb-card-title">会话</h3>
          <span class="cb-muted">{{ conversations.length }}</span>
        </div>
        <div class="conv-list">
          <button v-for="c in conversations" :key="c.id" class="conv-item" :class="{ active: c.id === activeId }" @click="selectConv(c.id)">
            <div class="conv-line">
              <span class="conv-name">{{ c.buyer_name || c.buyer_id }}</span>
              <StatusTag :status="c.status" />
            </div>
            <div class="conv-sub">{{ c.subject || '无主题' }}</div>
            <div class="conv-meta">{{ c.channel }} · {{ c.language }} · #{{ c.id }}</div>
          </button>
          <EmptyState v-if="!conversations.length" title="暂无会话" description="点击「模拟买家消息」创建一条" />
        </div>
      </section>

      <section class="cb-card msg-panel">
        <div class="cb-card-head">
          <h3 class="cb-card-title">消息 #{{ activeId || '—' }}</h3>
          <div style="display:flex; gap:8px; align-items:center">
            <el-select v-model="targetLang" size="small" style="width: 110px">
              <el-option label="English" value="en" /><el-option label="中文" value="zh" />
              <el-option label="日本語" value="ja" /><el-option label="Español" value="es" />
            </el-select>
            <el-button size="small" :disabled="!activeId" @click="loadMessages">刷新</el-button>
          </div>
        </div>
        <div class="msg-body">
          <div v-for="m in messages" :key="m.id" class="msg" :class="m.sender_type.toLowerCase()">
            <div class="msg-head">
              <span class="sender">{{ senderLabel(m) }}</span>
              <StatusTag :status="m.status" />
              <span class="cb-muted" style="margin-left:auto">{{ fmt(m.created_at) }}</span>
            </div>
            <div class="msg-content">{{ m.content }}</div>
            <div v-if="m.is_ai_draft" class="msg-actions">
              <el-input v-model="editTexts[m.id]" type="textarea" :rows="3" size="small" />
              <div class="acts">
                <el-button v-permission="buttonPermissionCode('/customer-service/console', 'use-customer-agent')" size="small" @click="translate(m.id)">翻译为目标语言</el-button>
                <el-button v-permission="buttonPermissionCode('/customer-service/console', 'send-message')" size="small" type="primary" :disabled="m.status === 'UNKNOWN'" @click="send(m.id)">人工确认并发送</el-button>
              </div>
            </div>
          </div>
          <EmptyState v-if="activeId && !messages.length" title="暂无消息" description="选择其他会话或创建新消息" />
          <EmptyState v-if="!activeId" title="请选择会话" description="左侧列表中选择一个买家会话" />
        </div>
        <div v-if="activeId" class="reply-box">
          <el-input v-model="compose" type="textarea" :rows="2" placeholder="直接输入买家消息（用于演示消息接入流程）" />
          <el-button v-permission="buttonPermissionCode('/customer-service/console', 'use-customer-agent')" type="primary" :loading="sending" @click="ingestInCurrent">接入并生成草稿</el-button>
        </div>
      </section>

      <aside class="right-panel">
        <section class="cb-card">
          <div class="cb-card-head"><h3 class="cb-card-title">售前商品推荐</h3>
            <span class="cb-muted">前 {{ recommendations.length }} / 3</span></div>
          <div class="cb-card-body">
            <div class="rec-search">
              <el-input v-model="recQuery" size="small" placeholder="买家需求，如：无线降噪耳机，预算 80 美元" @keyup.enter="loadRecommendations" />
              <el-button v-permission="buttonPermissionCode('/customer-service/console', 'use-customer-agent')" size="small" type="primary" :loading="recLoading" @click="loadRecommendations">推荐</el-button>
            </div>
            <div v-if="recommendations.length" class="rec-list">
              <div v-for="(r, i) in recommendations" :key="r.sku_id" class="rec-item">
                <div class="rec-head">
                  <span class="rec-rank">{{ i + 1 }}</span>
                  <span class="rec-name">{{ r.name }}</span>
                  <span class="rec-score">相似度 {{ (r.match_score * 100).toFixed(0) }}%</span>
                </div>
                <div class="rec-meta">{{ r.currency }} {{ r.price }} · 店铺 {{ r.store_code || '不限' }} · 库存 {{ r.on_hand }}</div>
                <div v-if="r.reasons?.length" class="rec-reasons">{{ r.reasons.join(' · ') }}</div>
              </div>
            </div>
            <EmptyState v-else title="暂无推荐" description="输入买家需求后按预算与真实库存召回前 3 个商品" />
            <div class="cb-hint" style="margin-top: 10px">推荐只依据真实商品、库存与订单事实；超预算或无库存的商品已淘汰。</div>
          </div>
        </section>

        <section class="cb-card" style="margin-top: 12px">
          <div class="cb-card-head"><h3 class="cb-card-title">意图与事实核验</h3></div>
          <div class="cb-card-body">
            <template v-if="lastIngest">
              <dl class="cb-kv">
                <dt>意图</dt><dd><el-tag size="small">{{ lastIngest.intent?.intent }}</el-tag> 置信度 {{ lastIngest.intent?.confidence }}</dd>
                <dt>订单核验</dt>
                <dd>
                  <span v-if="lastIngest.order_verification?.found" style="color: var(--cb-success)">已核实</span>
                  <span v-else-if="lastIngest.order_verification?.checked" style="color: var(--cb-danger)">订单号未通过核验</span>
                  <span v-else class="cb-muted">消息中未包含订单号</span>
                </dd>
                <dt>订单号</dt><dd class="cb-mono">{{ lastIngest.order_verification?.order_no || '—' }}</dd>
                <dt>状态/金额</dt><dd>{{ lastIngest.order_verification?.status || '—' }} / {{ lastIngest.order_verification?.amount ?? '—' }} {{ lastIngest.order_verification?.currency || '' }}</dd>
              </dl>
            </template>
            <EmptyState v-else title="尚未处理消息" description="接入消息后显示意图识别与订单核验结果" />
          </div>
        </section>

        <section class="cb-card" style="margin-top: 12px">
          <div class="cb-card-head"><h3 class="cb-card-title">知识检索结果</h3>
            <span class="cb-muted">{{ hits.length }} 条</span></div>
          <div class="cb-card-body">
            <div v-if="hits.length" class="hits">
              <div v-for="h in hits" :key="h.id" class="hit">
                <div class="hit-head">
                  <span class="hit-title">{{ h.title }}</span>
                  <el-tag size="small" type="info">{{ h.doc_type }}</el-tag>
                </div>
                <div class="hit-score">相关度 {{ (h.score * 100).toFixed(1) }}% · {{ h.provider }}</div>
                <div class="hit-text">{{ h.text }}</div>
              </div>
            </div>
            <EmptyState v-else title="暂无检索结果" description="接入消息后展示 RAG 命中内容" />
            <div class="cb-hint" style="margin-top: 10px">向量召回仅作提示，回复前必须核对 PostgreSQL 中的订单与商品事实。</div>
          </div>
        </section>
      </aside>
    </div>

    <el-dialog v-model="ingestVisible" title="模拟买家消息接入" width="520px">
      <el-form label-position="top">
        <el-form-item label="买家 ID"><el-input v-model="newMsg.buyer_id" /></el-form-item>
        <el-form-item label="语言">
          <el-select v-model="newMsg.language" style="width: 100%">
            <el-option label="English" value="en" /><el-option label="中文" value="zh" /><el-option label="日本語" value="ja" />
          </el-select>
        </el-form-item>
        <el-form-item label="消息内容">
          <el-input v-model="newMsg.content" type="textarea" :rows="4"
                    placeholder="Hi, my order MOCK-20261101-00001 has not arrived. I want a refund." />
        </el-form-item>
        <div class="cb-hint info">提示：包含真实订单号可用于验证「订单事实核验」链路；外部消息通道未配置时，发送状态记为 UNKNOWN。</div>
      </el-form>
      <template #footer>
        <el-button @click="ingestVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/customer-service/console', 'use-customer-agent')" type="primary" :loading="sending" @click="ingestNew">接入并生成草稿</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import EmptyState from '@/components/EmptyState.vue'
import { csApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const loading = ref(false)
const conversations = ref<any[]>([])
const messages = ref<any[]>([])
const activeId = ref<number | null>(null)
const lastIngest = ref<any>(null)
const hits = ref<any[]>([])
const editTexts = reactive<Record<number, string>>({})
const compose = ref('')
const sending = ref(false)
const ingestVisible = ref(false)
const targetLang = ref('en')
const newMsg = reactive({ buyer_id: 'buyer-demo', language: 'en', content: '' })
const recommendations = ref<any[]>([])
const recQuery = ref('')
const recLoading = ref(false)

const senderLabel = (m: any) => ({ BUYER: '买家', AGENT: '客服', AI_DRAFT: 'AI 草稿', SYSTEM: '系统' } as any)[m.sender_type] || m.sender_type
const fmt = (s: string) => (s ? new Date(s).toLocaleString() : '')

async function loadRecommendations () {
  recLoading.value = true
  try {
    const res = await csApi.recommendProducts({ query: recQuery.value, limit: 3 })
    recommendations.value = res?.items || []
  } catch (e: any) {
    recommendations.value = []
    ElMessage.error(e?.response?.data?.message || '推荐失败，请检查商品与库存数据')
  } finally { recLoading.value = false }
}

async function loadAll() {
  loading.value = true
  try {
    conversations.value = await csApi.conversations()
    if (!activeId.value && conversations.value.length) {
      activeId.value = conversations.value[0].id
      await loadMessages()
    }
  } finally {
    loading.value = false
  }
}

async function selectConv(id: number) {
  activeId.value = id
  await loadMessages()
}

async function loadMessages() {
  if (!activeId.value) return
  messages.value = await csApi.messages(activeId.value)
  for (const m of messages.value) {
    if (m.is_ai_draft && editTexts[m.id] === undefined) editTexts[m.id] = m.content
  }
}

function applyIngest(r: any) {
  lastIngest.value = r
  hits.value = r.draft?.knowledge_hits || []
  activeId.value = r.conversation_id
  if (r.draft?.notice) ElMessage.warning(r.draft.notice)
}

async function ingestNew() {
  if (!newMsg.content.trim()) return ElMessage.warning('请输入消息内容')
  sending.value = true
  try {
    const r = await csApi.ingest({ ...newMsg })
    applyIngest(r)
    ingestVisible.value = false
    newMsg.content = ''
    await loadAll()
    await loadMessages()
    ElMessage.success('消息已接入，AI 草稿待人工确认')
  } finally {
    sending.value = false
  }
}

async function ingestInCurrent() {
  if (!compose.value.trim()) return
  sending.value = true
  try {
    const r = await csApi.ingest({ content: compose.value, conversation_id: activeId.value, buyer_id: 'buyer-demo', language: 'en' })
    applyIngest(r)
    compose.value = ''
    await loadMessages()
    await loadAll()
  } finally {
    sending.value = false
  }
}

async function send(messageId: number) {
  const r = await csApi.send(messageId, editTexts[messageId])
  ElMessage.warning(r.detail || `发送状态：${r.status}`)
  await loadMessages()
}

async function translate(messageId: number) {
  const text = editTexts[messageId]
  const r: any = await csApi.translate(text, targetLang.value)
  editTexts[messageId] = r.translated_text
  ElMessage.success(`已翻译为 ${r.target_language}${r.is_mock ? '（MOCK 适配器）' : ''}`)
}

onMounted(loadAll)
</script>

<style scoped>
.rec-search { display: flex; gap: 8px; align-items: center; margin-bottom: 10px; }
.rec-list { display: flex; flex-direction: column; gap: 10px; }
.rec-item { border: 1px solid var(--cb-border, #e5e9f0); border-radius: 8px; padding: 8px 10px; }
.rec-head { display: flex; align-items: center; gap: 8px; }
.rec-rank { width: 18px; height: 18px; border-radius: 9px; background: var(--cb-primary, #409eff); color: #fff; font-size: 11px; line-height: 18px; text-align: center; flex: 0 0 18px; }
.rec-name { font-size: 13px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rec-score { margin-left: auto; font-size: 11px; color: var(--cb-primary, #409eff); white-space: nowrap; }
.rec-meta { font-size: 12px; color: #94a3b8; margin-top: 3px; }
.rec-reasons { font-size: 11px; color: #93a2b8; margin-top: 3px; }

.cs-layout { display: grid; grid-template-columns: 236px minmax(0, 1fr) 300px; gap: 12px; align-items: start; }
.conv-panel, .msg-panel { height: calc(100vh - 200px); display: flex; flex-direction: column; }
.conv-list { overflow: auto; padding: 6px; }
.conv-item {
  width: 100%; text-align: left; border: 1px solid transparent; background: transparent;
  border-radius: 6px; padding: 8px 10px; cursor: pointer; margin-bottom: 2px;
}
.conv-item:hover { background: #f7f8fa; }
.conv-item.active { background: var(--cb-primary-soft); border-color: #cfd8fb; }
.conv-line { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.conv-name { font-size: 12.5px; font-weight: 600; }
.conv-sub { font-size: 11.5px; color: var(--cb-text-secondary); margin-top: 3px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.conv-meta { font-size: 10.5px; color: var(--cb-text-muted); margin-top: 2px; }
.msg-body { flex: 1; overflow: auto; padding: 12px; background: #fbfbfc; }
.msg { background: #fff; border: 1px solid var(--cb-border); border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; }
.msg.ai_draft { border-color: #cfd8fb; background: #fcfdff; }
.msg-head { display: flex; align-items: center; gap: 8px; font-size: 11.5px; margin-bottom: 6px; }
.sender { font-weight: 600; }
.msg-content { font-size: 12.5px; line-height: 1.7; white-space: pre-wrap; }
.msg-actions { margin-top: 8px; border-top: 1px dashed var(--cb-border); padding-top: 8px; }
.acts { display: flex; gap: 8px; margin-top: 6px; }
.reply-box { border-top: 1px solid var(--cb-border); padding: 10px; display: flex; gap: 8px; align-items: flex-end; }
.right-panel { display: flex; flex-direction: column; }
.hits { display: flex; flex-direction: column; gap: 8px; }
.hit { border: 1px solid var(--cb-border); border-radius: 6px; padding: 8px 10px; background: #fafbfc; }
.hit-head { display: flex; justify-content: space-between; gap: 8px; align-items: center; }
.hit-title { font-size: 12px; font-weight: 600; }
.hit-score { font-size: 10.5px; color: var(--cb-text-muted); margin: 3px 0; }
.hit-text { font-size: 11.5px; color: var(--cb-text-secondary); line-height: 1.6; max-height: 70px; overflow: hidden; }
@media (max-width: 1300px) { .cs-layout { grid-template-columns: 1fr; } .conv-panel, .msg-panel { height: auto; max-height: 520px; } }
</style>
