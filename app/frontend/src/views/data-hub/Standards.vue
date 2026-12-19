<template>
  <div class="cb-page">
    <PageHeader title="数据标准"
      description="标准字段、清洗规则、映射版本与汇率口径的唯一事实源。规则分 ERROR / WARN 两级：违反 ERROR 的行进异常区，违反 WARN 只标注不阻断；未知值一律留空，真实零值单独标记。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/datahub/standards</el-tag>
        <el-tag size="small" type="warning">映射版本 m1 · 清洗规则 dh-std-v1</el-tag>
      </template>
    </PageHeader>

    <div class="grid">
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">标准字段（{{ d.std_fields?.length || 0 }}）</h3></div>
        <div class="cb-card-body tight">
          <el-table :data="d.std_fields || []" size="small" border max-height="420">
            <el-table-column prop="field" label="字段" width="150" />
            <el-table-column prop="label" label="中文名" min-width="120" />
            <el-table-column label="必填" width="80">
              <template #default="{ row }">
                <el-tag size="small" :type="['title', 'price'].includes(row.field) ? 'danger' : 'info'">
                  {{ ['title', 'price'].includes(row.field) ? '必填' : '可选' }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">清洗与校验规则</h3></div>
        <div class="cb-card-body tight">
          <el-table :data="d.rules || []" size="small" border>
            <el-table-column prop="code" label="规则" width="180" />
            <el-table-column prop="desc" label="说明" min-width="220" />
            <el-table-column label="级别" width="90">
              <template #default="{ row }">
                <el-tag size="small" :type="row.level === 'ERROR' ? 'danger' : 'warning'">{{ row.level }}</el-tag>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </section>
    </div>

    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">折算口径</h3>
        <span class="hint">{{ d.fx?.source }}</span></div>
      <div class="cb-card-body">
        <div class="fx">
          <div v-for="(v, k) in d.fx?.table || {}" :key="k" class="fx-item">
            <span>{{ k }} → CNY</span><b>{{ v }}</b>
          </div>
        </div>
        <p class="note">统一资产同时保留原币价、折算价与所用汇率，便于成本与选品口径复核；汇率缺失时留空，不填 0。</p>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import PageHeader from '@/components/PageHeader.vue'
import { datahubApi } from '@/api'

const d = ref<any>({})
onMounted(async () => { d.value = await datahubApi.standards() })
</script>

<style scoped>
.grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 14px; }
.hint { font-size: 12px; color: #94a3b8; }
.fx { display: flex; gap: 10px; flex-wrap: wrap; }
.fx-item { border: 1px solid #eef1f4; border-radius: 6px; padding: 8px 12px; font-size: 12px; }
.fx-item span { color: #94a3b8; margin-right: 6px; }
.note { font-size: 12px; color: #64748b; margin-top: 10px; }
</style>
