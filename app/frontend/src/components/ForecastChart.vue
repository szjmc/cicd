<template>
  <div class="fc">
    <EChart :option="option" :height="height" />
    <div class="fc-legend cb-muted">
      <span class="dot hist" />历史实际
      <span class="dot fcst" />预测中值
      <span class="band" />预测区间（残差分位）
      <span v-if="intervalMethod" class="cb-mono">· {{ intervalMethod }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import EChart from './EChart.vue'

const props = withDefaults(defineProps<{
  history?: { date: string; qty: number }[]
  forecast?: { date: string; qty: number; lower?: number; upper?: number }[]
  height?: number
  title?: string
}>(), { history: () => [], forecast: () => [], height: 300 })

const intervalMethod = computed(() => (props.forecast[0] as any)?.interval_method || '')

const option = computed(() => {
  const hist = props.history || []
  const fcst = props.forecast || []
  const dates = [...hist.map((h) => h.date), ...fcst.map((f) => f.date)]
  const lower = [...new Array(hist.length).fill(null), ...fcst.map((f) => f.lower ?? null)]
  const band = [...new Array(hist.length).fill(null),
    ...fcst.map((f) => (typeof f.upper === 'number' && typeof f.lower === 'number'
      ? Number((f.upper - f.lower).toFixed(3)) : null))]
  return {
    tooltip: { trigger: 'axis' },
    legend: { show: false },
    grid: { left: 44, right: 18, top: 24, bottom: 28 },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 10 }, boundaryGap: false },
    yAxis: { type: 'value', name: props.title || '销量', nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 } },
    series: [
      { name: '历史实际', type: 'line', data: [...hist.map((h) => h.qty), ...new Array(fcst.length).fill(null)],
        smooth: true, showSymbol: false, lineStyle: { width: 1.6 }, color: '#7a8699' },
      { name: '下限', type: 'line', data: lower, stack: 'interval', showSymbol: false,
        lineStyle: { opacity: 0 }, areaStyle: { opacity: 0 }, silent: true, tooltip: { show: false } },
      { name: '区间', type: 'line', data: band, stack: 'interval', showSymbol: false,
        lineStyle: { opacity: 0 }, areaStyle: { opacity: 0.18, color: '#3f7ae0' }, silent: true,
        tooltip: { show: false } },
      { name: '预测中值', type: 'line', data: [...new Array(hist.length).fill(null), ...fcst.map((f) => f.qty)],
        smooth: true, symbolSize: 5, lineStyle: { width: 2, type: 'dashed' }, color: '#3f7ae0' }
    ]
  }
})
</script>

<style scoped>
.fc-legend { display: flex; align-items: center; gap: 6px; font-size: 10.5px; }
.dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
.dot.hist { background: #7a8699; }
.dot.fcst { background: #3f7ae0; }
.band { width: 14px; height: 8px; border-radius: 2px; background: rgba(63, 122, 224, .18); display: inline-block; margin-left: 8px; }
</style>
