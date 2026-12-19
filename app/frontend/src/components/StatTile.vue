<template>
  <div class="cb-card cb-stat">
    <div class="cb-stat-tile" :class="tileTone">
      <el-icon><component :is="resolvedIcon" /></el-icon>
    </div>
    <div class="cb-stat-main">
      <div class="cb-stat-label">
        <span class="cb-stat-label-text">{{ label }}</span>
        <el-tooltip v-if="hint" :content="hint" placement="top">
          <el-icon class="cb-stat-info"><InfoFilled /></el-icon>
        </el-tooltip>
        <span v-if="delta" class="cb-stat-delta" :class="{ down: deltaTone === 'down' }">
          <el-icon :size="10"><CaretTop v-if="deltaTone !== 'down'" /><CaretBottom v-else /></el-icon>
          {{ delta }}
        </span>
      </div>
      <div class="cb-stat-value" :style="valueStyle">{{ value }}</div>
      <div v-if="sub" class="cb-stat-sub">{{ sub }}</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  label: string
  value: string | number
  sub?: string
  hint?: string
  tone?: 'default' | 'warning' | 'danger' | 'success'
  icon?: string
  delta?: string
  deltaTone?: 'up' | 'down'
}>()

const valueStyle = computed(() => {
  if (props.tone === 'warning') return { color: 'var(--cb-warning)' }
  if (props.tone === 'danger') return { color: 'var(--cb-danger)' }
  if (props.tone === 'success') return { color: 'var(--cb-success)' }
  return {}
})

// 未显式传 icon 时按标签关键词推断，保证所有页面的 KPI 卡视觉一致
const ICON_RULES: [RegExp, string][] = [
  [/销售额|金额|毛利|收入|营收|预算/, 'Money'],
  [/订单/, 'Tickets'],
  [/库存|SKU|在途|仓/, 'Box'],
  [/任务|运行|耗时/, 'Timer'],
  [/审批|审核|待办/, 'Stamp'],
  [/预测|WAPE|回测|模型/, 'TrendCharts'],
  [/会话|客户|客服|工单|消息/, 'Service'],
  [/内容|素材|合规/, 'MagicStick'],
  [/风险|异常|失败|缺货/, 'Warning'],
  [/Agent|技能|Skill/, 'Cpu'],
  [/用户|角色|权限/, 'User'],
  [/平台|占比|结构/, 'PieChart'],
  [/趋势|环比|增长/, 'DataLine']
]
const resolvedIcon = computed(() => {
  if (props.icon) return props.icon
  const hit = ICON_RULES.find(([re]) => re.test(props.label))
  return hit ? hit[1] : 'DataBoard'
})

// 图标底色跟随语义：告警橙、危险红、成功绿，其余按序使用蓝/紫轮转
const tileTone = computed(() => {
  if (props.tone === 'warning') return 'orange'
  if (props.tone === 'danger') return 'red'
  if (props.tone === 'success') return 'green'
  const rot = ['', 'violet', 'orange', 'green', 'red']
  const idx = Math.abs(hash(props.label)) % rot.length
  return rot[idx]
})

function hash(s: string) {
  let h = 0
  for (let i = 0; i < s.length; i += 1) h = (h * 31 + s.charCodeAt(i)) | 0
  return h
}
</script>

<style scoped>
.cb-stat-label-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cb-stat-info { font-size: 12px; color: #c3d0e4; cursor: help; flex: 0 0 auto; }
.cb-stat-info:hover { color: var(--cb-primary); }
</style>
