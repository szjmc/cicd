<template>
  <div class="wave-wrap">
    <el-tooltip v-if="points.length" placement="top" :show-after="120" :disabled="!points.length">
      <template #content>
        <div class="wave-tip">
          <div class="wave-tip-title">{{ title }}{{ rangeSuffix }}</div>
          <div v-for="p in points" :key="p.month" class="wave-tip-row">
            <span class="wave-tip-month">{{ p.month }}</span>
            <span class="wave-tip-value">{{ formatValue(p) }}</span>
          </div>
          <div class="wave-tip-note">口径：页面“近月购买提示”下限，非精确销量、非卖家后台订单数</div>
        </div>
      </template>
      <svg class="wave-svg" :width="width" :height="height" :viewBox="`0 0 ${width} ${height}`" style="max-width: 100%" preserveAspectRatio="xMidYMid meet" role="img" :aria-label="ariaLabel">
        <defs>
          <linearGradient :id="gradientId" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#409eff" stop-opacity="0.26" />
            <stop offset="100%" stop-color="#409eff" stop-opacity="0.02" />
          </linearGradient>
        </defs>
        <line class="wave-base" :x1="pad" :y1="height - pad" :x2="width - pad" :y2="height - pad" />
        <path v-if="areaPath" :d="areaPath" :fill="`url(#${gradientId})`" />
        <path v-if="linePath" :d="linePath" class="wave-line" :class="{ dashed: points.length < 2 }" />
        <circle v-for="p in coords" :key="p.month" :cx="p.x" :cy="p.y" r="2.6" class="wave-dot" />
        <text v-if="peak" :x="peak.x" :y="Math.max(peak.y - 6, 9)" class="wave-label" text-anchor="middle">{{ peak.label }}</text>
      </svg>
    </el-tooltip>
    <span v-else class="wave-empty">{{ emptyText }}</span>
    <div v-if="points.length" class="wave-caption">{{ caption }}</div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  points?: { month: string; lower_bound?: number | null; label?: string | null }[]
  width?: number
  height?: number
  title?: string
  emptyText?: string
}>(), { width: 132, height: 40, title: '按月购买提示下限', emptyText: '无近月购买提示' })

const pad = 6
const gradientId = `wave-grad-${Math.random().toString(36).slice(2, 9)}`

const points = computed(() => (props.points || []).filter(p => p && p.month))
const values = computed(() => points.value.map(p => Number(p.lower_bound ?? 0)))
const maxValue = computed(() => Math.max(0, ...values.value))
const minValue = computed(() => Math.min(...(values.value.length ? values.value : [0])))

/** 把每月一个观测点映射到画布坐标；只有一个月时画在中间，避免伪造趋势。 */
const coords = computed(() => {
  const list = points.value
  if (!list.length) return []
  const innerW = props.width - pad * 2
  const innerH = props.height - pad * 2
  const span = maxValue.value - minValue.value
  const step = list.length > 1 ? innerW / (list.length - 1) : 0
  return list.map((p, i) => {
    const value = Number(p.lower_bound ?? 0)
    const ratio = span > 0 ? (value - minValue.value) / span : (list.length > 1 ? 0.5 : 0)
    return {
      month: p.month,
      label: p.label || '',
      value,
      x: list.length > 1 ? pad + i * step : pad + innerW / 2,
      y: props.height - pad - ratio * innerH
    }
  })
})

const linePath = computed(() => {
  if (!coords.value.length) return ''
  if (coords.value.length === 1) {
    const p = coords.value[0]
    return `M ${p.x} ${p.y} L ${p.x} ${p.y}`
  }
  return coords.value.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ')
})

const areaPath = computed(() => {
  if (coords.value.length < 2) return ''
  const first = coords.value[0]
  const last = coords.value[coords.value.length - 1]
  return `${linePath.value} L ${last.x.toFixed(1)} ${props.height - pad} L ${first.x.toFixed(1)} ${props.height - pad} Z`
})

const peak = computed(() => {
  if (!coords.value.length) return null
  const best = coords.value.reduce((a, b) => (b.value > a.value ? b : a), coords.value[0])
  return { ...best, label: formatShort(best.value) }
})

const caption = computed(() => {
  const n = points.value.length
  if (!n) return ''
  if (n === 1) return `仅 ${points.value[0].month} 1 个月观测`
  return `${points.value[0].month} ~ ${points.value[n - 1].month} · ${n} 个月`
})

const ariaLabel = computed(() => `按月购买提示走势：${points.value.map(p => `${p.month} ${formatShort(Number(p.lower_bound ?? 0))}`).join('，')}`)

/** 提示标题里的观测区间，便于一眼确认这是哪几个月的数据。 */
const rangeSuffix = computed(() => {
  const n = points.value.length
  if (!n) return ''
  if (n === 1) return `（${points.value[0].month}）`
  return `（${points.value[0].month} ~ ${points.value[n - 1].month}）`
})

function formatShort (value: number) {
  if (!Number.isFinite(value)) return '—'
  if (value >= 1000) return `${Math.round(value / 100) / 10}K`
  if (value >= 100) return String(Math.round(value))
  return String(value)
}
function formatValue (p: { lower_bound?: number | null; label?: string | null }) {
  const value = Number(p.lower_bound ?? 0)
  return `≥ ${formatShort(value)}${p.label ? `（${p.label}）` : ''}`
}
</script>

<style scoped>
.wave-wrap { display: inline-flex; flex-direction: column; align-items: flex-start; gap: 1px; }
.wave-svg { display: block; overflow: visible; max-width: 100%; }
.wave-base { stroke: #e8eef9; stroke-width: 1; stroke-dasharray: 3 3; }
.wave-line { fill: none; stroke: #409eff; stroke-width: 1.6; stroke-linejoin: round; stroke-linecap: round; }
.wave-line.dashed { stroke-dasharray: 2 2; }
.wave-dot { fill: #fff; stroke: #409eff; stroke-width: 1.4; transform-box: fill-box; transform-origin: center; transition: transform .12s ease; }
.wave-dot:hover { transform: scale(1.9); }
/* 峰值标签与装饰线不拦截指针事件，否则会挡住峰值数据点的 hover tooltip */
.wave-label, .wave-base { pointer-events: none; }
.wave-caption { font-size: 10px; color: #93a2b8; line-height: 1.2; }
.wave-empty { font-size: 11px; color: #a8b3c4; }
.wave-tip { font-size: 12px; line-height: 1.7; max-width: 260px; }
.wave-tip-title { font-weight: 600; margin-bottom: 2px; }
.wave-tip-row { display: flex; justify-content: space-between; gap: 14px; }
.wave-tip-month { color: #909399; }
.wave-tip-note { margin-top: 4px; color: #909399; font-size: 11px; }
</style>
