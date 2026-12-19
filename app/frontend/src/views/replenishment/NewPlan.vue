<template>
  <div class="cb-page">
    <PageHeader title="发起补货" description="选择 SKU 与补货方式，预览确定性计算结果后提交。提交时保存计算快照与幂等键，重复提交不会生成重复计划。">
      <template #actions><el-button @click="$router.push('/replenishment/plans')">查看计划</el-button></template>
    </PageHeader>

    <div class="cb-grid cols-2">
      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">参数</h3></div>
        <div class="cb-card-body">
          <el-form label-position="top">
            <el-form-item label="SKU">
              <el-select v-model="form.sku_id" filterable style="width: 100%" @change="reset">
                <el-option v-for="s in skus" :key="s.id" :label="`${s.sku_code} (#${s.id})`" :value="s.id" />
              </el-select>
            </el-form-item>
            <el-form-item label="补货方式">
              <el-radio-group v-model="form.plan_type" @change="reset">
                <el-radio-button value="SMART">智能补货（读取预测）</el-radio-button>
                <el-radio-button value="NORMAL">普通补货（历史代理）</el-radio-button>
              </el-radio-group>
            </el-form-item>
            <el-alert v-if="form.plan_type === 'SMART' && !runs.length" type="info" show-icon :closable="false"
                      title="暂无成功的销量预测：智能补货需要引用已保存的成功预测"
                      description="请先在「M5 销量预测 · 预测工作台」运行一次预测；或切换为普通补货（使用历史销量代理，结果仅作参考）。"
                      style="margin-bottom: 12px" />
            <el-form-item v-if="form.plan_type === 'SMART'" label="预测任务（留空则用该 SKU 最近成功预测）">
              <el-select v-model="form.forecast_run_id" clearable placeholder="自动选择" style="width: 100%">
                <el-option v-for="r in runs" :key="r.id" :label="`Run #${r.id} · ${r.horizon_days} 天 · ${r.model_version}`" :value="r.id" />
              </el-select>
            </el-form-item>
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 0 12px">
              <el-form-item label="安全库存天数"><el-input-number v-model="form.safety_days" :min="0" :max="60" style="width: 100%" /></el-form-item>
              <el-form-item label="幂等键（可选）"><el-input v-model="idempotencyKey" placeholder="自动生成" /></el-form-item>
            </div>
          </el-form>
          <div style="display: flex; gap: 8px; margin-top: 4px">
            <el-button v-permission="buttonPermissionCode('/replenishment', 'run-replenishment')" type="primary" :loading="previewing" :disabled="!form.sku_id" @click="preview">预览计算</el-button>
            <el-button v-permission="buttonPermissionCode('/replenishment', 'run-replenishment')" :disabled="!previewData" :loading="submitting" @click="submit">提交（进入待审批）</el-button>
          </div>
          <div class="cb-hint" style="margin-top: 12px">
            预览与提交使用同一套确定性公式：qty = ceil(日需求 × (采购周期 + 复核周期) + 安全库存 − (在库 − 已承诺) − 在途)，并向上取整到 MOQ。
          </div>
        </div>
      </section>

      <section class="cb-card">
        <div class="cb-card-head"><h3 class="cb-card-title">计算结果</h3>
          <StatusTag v-if="previewData" :status="previewData.plan_type === 'SMART' ? 'SUCCESS' : 'PENDING'"
                     :label="previewData.plan_type === 'SMART' ? '基于已保存预测' : '历史代理值'" /></div>
        <div class="cb-card-body">
          <template v-if="previewData">
            <div class="calc-grid">
              <div class="calc-item"><span class="cb-muted">当前库存</span><b>{{ previewData.calculation.on_hand }}</b></div>
              <div class="calc-item"><span class="cb-muted">在途</span><b>{{ previewData.calculation.in_transit }}</b></div>
              <div class="calc-item"><span class="cb-muted">已承诺</span><b>{{ previewData.calculation.committed }}</b></div>
              <div class="calc-item"><span class="cb-muted">可用</span><b>{{ previewData.calculation.available }}</b></div>
              <div class="calc-item"><span class="cb-muted">日均需求</span><b>{{ previewData.calculation.daily_demand }}</b></div>
              <div class="calc-item"><span class="cb-muted">安全库存</span><b>{{ previewData.calculation.safety_stock }}</b></div>
              <div class="calc-item"><span class="cb-muted">目标库存</span><b>{{ previewData.calculation.target_stock }}</b></div>
              <div class="calc-item"><span class="cb-muted">采购周期</span><b>{{ previewData.calculation.lead_time_days }} 天</b></div>
            </div>
            <div class="result-box">
              <div>
                <div class="cb-muted">建议补货数量</div>
                <div class="big">{{ previewData.calculation.suggested_qty }} <span class="unit">件</span></div>
              </div>
              <div>
                <div class="cb-muted">预计金额</div>
                <div class="big">{{ previewData.calculation.suggested_amount }} <span class="unit">{{ previewData.currency }}</span></div>
              </div>
              <div>
                <div class="cb-muted">可支撑天数</div>
                <div class="big">{{ previewData.calculation.days_of_cover ?? '—' }}</div>
              </div>
            </div>
            <el-alert v-for="(w, i) in previewData.warnings" :key="i" :title="w" type="warning" :closable="false" show-icon style="margin-top: 8px" />
          </template>
          <el-alert v-else-if="previewError" type="error" :closable="false" show-icon
                    :title="previewError" style="margin-bottom: 12px" />
          <EmptyState v-if="!previewData" title="尚未计算" :description="previewError ? '请根据提示调整条件后重新计算' : '选择 SKU 后点击「预览计算」'" />
        </div>
      </section>
    </div>

    <section v-if="submitResult" class="cb-card" style="margin-top: 12px">
      <div class="cb-card-head"><h3 class="cb-card-title">提交结果</h3></div>
      <div class="cb-card-body">
        <dl class="cb-kv">
          <dt>计划号</dt><dd class="cb-mono">{{ submitResult.plan_no || submitResult.plan_id }}</dd>
          <dt>状态</dt><dd><StatusTag :status="submitResult.status" /></dd>
          <dt>建议数量 / 金额</dt><dd>{{ submitResult.suggested_qty }} 件 / {{ submitResult.suggested_amount }} {{ submitResult.currency }}</dd>
          <dt>幂等去重</dt><dd>{{ submitResult.deduplicated ? '是（返回已存在计划）' : '否（新建计划）' }}</dd>
        </dl>
        <el-button size="small" style="margin-top: 10px" @click="$router.push('/replenishment/approval')">前往审批中心</el-button>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import EmptyState from '@/components/EmptyState.vue'
import { forecastApi, replenishmentApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const skus = ref<any[]>([])
const runs = ref<any[]>([])
const previewData = ref<any>(null)
const previewError = ref('')
const previewing = ref(false)
const submitting = ref(false)
const submitResult = ref<any>(null)
const idempotencyKey = ref(`ui-${Date.now()}`)
const form = reactive({ sku_id: undefined as number | undefined, plan_type: 'SMART', forecast_run_id: undefined as number | undefined, safety_days: 7 })

function reset() {
  previewData.value = null
  previewError.value = ''

  submitResult.value = null
  idempotencyKey.value = `ui-${Date.now()}`
}

async function preview() {
  if (!form.sku_id) return
  previewing.value = true
  try {
    previewData.value = await replenishmentApi.preview({
      sku_id: form.sku_id, plan_type: form.plan_type,
      forecast_run_id: form.forecast_run_id, safety_days: form.safety_days
    })
  } catch (e: any) {
    previewData.value = null
    previewError.value = e?.message || '预览计算失败'
  } finally {
    previewing.value = false
  }
}

async function submit() {
  if (!form.sku_id) return
  submitting.value = true
  try {
    submitResult.value = await replenishmentApi.submit({
      sku_id: form.sku_id, plan_type: form.plan_type, forecast_run_id: form.forecast_run_id,
      safety_days: form.safety_days, idempotency_key: idempotencyKey.value
    })
    ElMessage.success('补货计划已提交，等待审批')
  } finally {
    submitting.value = false
  }
}

onMounted(async () => {
  const [s, r] = await Promise.all([forecastApi.skus(), forecastApi.runs()])
  skus.value = s
  runs.value = (r || []).filter((x: any) => x.status === 'SUCCESS')
  if (!runs.value.length) {
    // 没有成功的预测任务时，默认普通补货，避免首屏必然失败
    form.plan_type = 'NORMAL'
  }
  if (skus.value.length) form.sku_id = skus.value[0].id
})
</script>

<style scoped>
.calc-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; }
.calc-item { border: 1px solid var(--cb-border); border-radius: 6px; padding: 8px 10px; background: #fafbfc; display: flex; flex-direction: column; gap: 3px; font-size: 11.5px; }
.calc-item b { font-size: 15px; }
.result-box { display: flex; gap: 32px; margin-top: 14px; padding-top: 14px; border-top: 1px dashed var(--cb-border); flex-wrap: wrap; }
.big { font-size: 24px; font-weight: 600; letter-spacing: -0.5px; }
.unit { font-size: 12px; color: var(--cb-text-muted); font-weight: 400; }
@media (max-width: 900px) { .calc-grid { grid-template-columns: 1fr 1fr; } }
</style>
