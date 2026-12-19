<template>
  <div class="cb-page">
    <PageHeader title="数据质量"
      description="六个维度分开打分：完整性、准确性、一致性、唯一性、时效性、可信度。缺失、采集失败、真实零值分别计数——三者绝不混为一谈，也不会把未知值当成 0 拉低均价。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/datahub/quality</el-tag>
        <el-tag size="small" type="warning">规则版本 q1</el-tag>
      </template>
      <template #actions><el-button size="small" @click="load">刷新</el-button></template>
    </PageHeader>

    <div class="grid">
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">最新报告</h3>
          <el-tag v-if="d.latest" size="small" :type="d.latest.status === 'PASS' ? 'success' : d.latest.status === 'WARN' ? 'warning' : 'danger'">
            {{ d.latest.status }}
          </el-tag>
        </div>
        <div class="cb-card-body">
          <div v-if="d.latest">
            <div class="score">{{ (Number(d.latest.overall) * 100).toFixed(1) }}<small>分</small></div>
            <div class="sub">范围 {{ d.latest.scope_type }} #{{ d.latest.scope_id }} · {{ fmt(d.latest.checked_at) }}</div>
            <div class="dims">
              <div v-for="(v, k) in d.latest.dimensions" :key="k" class="dim">
                <div class="dn">{{ d.dimension_labels?.[k] || k }}</div>
                <el-progress :percentage="Math.round(Number(v) * 100)" :stroke-width="8"
                  :status="Number(v) >= 0.85 ? 'success' : Number(v) >= 0.6 ? 'warning' : 'exception'" />
                <div class="dw">权重 {{ ((d.weights?.[k] || 0) * 100).toFixed(0) }}%</div>
              </div>
            </div>
          </div>
          <div v-else class="cb-empty">暂无质量报告</div>
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">问题与计数</h3></div>
        <div class="cb-card-body">
          <template v-if="d.latest">
            <div class="metrics">
              <div><span>记录数</span><b>{{ d.latest.metrics?.rows }}</b></div>
              <div><span>字段缺失</span><b>{{ d.latest.metrics?.missing_fields }}</b></div>
              <div><span>真实零值</span><b>{{ d.latest.metrics?.true_zero }}</b></div>
              <div><span>异常行</span><b>{{ d.latest.metrics?.exception_rows }}</b></div>
              <div><span>重复</span><b>{{ d.latest.metrics?.duplicates }}</b></div>
              <div><span>采集失败</span><b>{{ d.latest.metrics?.collect_failed }}</b></div>
            </div>
            <el-table :data="d.latest.issues || []" size="small" border class="issues">
              <el-table-column prop="code" label="问题" width="170" />
              <el-table-column prop="count" label="数量" width="80" />
              <el-table-column prop="message" label="说明" min-width="220" />
            </el-table>
          </template>
          <div v-else class="cb-empty">暂无</div>
        </div>
      </section>
    </div>

    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">历史报告</h3></div>
      <div class="cb-card-body tight">
        <el-table :data="d.history || []" size="small" border max-height="360">
          <el-table-column prop="id" label="#" width="70" />
          <el-table-column prop="scope_type" label="范围" width="150" />
          <el-table-column prop="scope_id" label="对象" width="90" />
          <el-table-column label="总分" width="90"><template #default="{ row }">{{ (Number(row.overall) * 100).toFixed(1) }}</template></el-table-column>
          <el-table-column label="状态" width="90"><template #default="{ row }"><StatusTag :status="row.status" /></template></el-table-column>
          <el-table-column label="时间" width="160"><template #default="{ row }">{{ fmt(row.checked_at) }}</template></el-table-column>
        </el-table>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import { datahubApi } from '@/api'

const d = ref<any>({})
const fmt = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 19) : '—')
onMounted(async () => { d.value = await datahubApi.quality() })
async function load () { d.value = await datahubApi.quality() }
</script>

<style scoped>
.grid { display: grid; grid-template-columns: 1.2fr 1fr; gap: 14px; margin-bottom: 14px; }
.score { font-size: 40px; font-weight: 700; color: #059669; }
.score small { font-size: 13px; color: #94a3b8; margin-left: 3px; }
.sub { font-size: 12px; color: #94a3b8; }
.dims { display: grid; grid-template-columns: 1fr 1fr; gap: 10px 18px; margin-top: 12px; }
.dn { font-size: 12px; color: #475569; margin-bottom: 2px; }
.dw { font-size: 11px; color: #94a3b8; }
.metrics { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.metrics > div { border: 1px solid #eef1f4; border-radius: 6px; padding: 8px 10px; }
.metrics span { display: block; font-size: 11px; color: #94a3b8; }
.metrics b { font-size: 15px; }
.issues { margin-top: 10px; }
</style>
