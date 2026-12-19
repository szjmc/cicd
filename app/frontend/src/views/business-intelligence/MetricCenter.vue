<template>
  <div class="cb-page">
    <PageHeader
      title="指标管理 · 数据绑定 · 模拟应用"
      description="自定义指标代码与展示规则；指标数据支持 REST / MCP / SIMULATION 三类接入方式；模拟应用用于接口联调，返回值必须显式配置。"
    />

    <el-alert type="info" :closable="false" show-icon style="margin-bottom: 12px">
      <template #title>
        模拟应用只回显已配置的响应，不代表接入真实数据源；手动同步取不到数据时不会写入任何数据点。
      </template>
    </el-alert>

    <el-tabs v-model="tab" class="cb-tabs">
      <!-- ───────────────────────── 指标定义 ───────────────────────── -->
      <el-tab-pane label="指标定义" name="metrics">
        <section class="cb-card">
          <div class="cb-card-head">
            <h3 class="cb-card-title">指标列表</h3>
            <div>
              <el-button size="small" @click="loadMetrics" :loading="loadingMetrics">刷新</el-button>
              <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" size="small" type="primary" @click="openMetricForm()">新建指标</el-button>
            </div>
          </div>
          <div class="cb-card-body tight">
            <el-table :data="metrics" size="small" v-loading="loadingMetrics" highlight-current-row
                      @current-change="(r:any)=> r && (selectedMetric = r)">
              <el-table-column prop="metric_code" label="指标代码" min-width="160" show-overflow-tooltip />
              <el-table-column prop="metric_name" label="指标名称" min-width="140" show-overflow-tooltip />
              <el-table-column prop="platform_code" label="平台" width="110" />
              <el-table-column prop="unit" label="单位" width="80" />
              <el-table-column label="展示规则" min-width="150">
                <template #default="{ row }">
                  <span v-if="row.display_rule">{{ JSON.stringify(row.display_rule) }}</span>
                  <span v-else class="cb-muted">—</span>
                </template>
              </el-table-column>
              <el-table-column label="启用" width="80" align="center">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.is_active ? 'success' : 'info'">{{ row.is_active ? '启用' : '停用' }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="180" align="right">
                <template #default="{ row }">
                  <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" link size="small" @click="openMetricForm(row)">编辑</el-button>
                  <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" link size="small" @click="openBindings(row)">数据绑定</el-button>
                  <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" link size="small" type="danger" @click="removeMetric(row)">删除</el-button>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </section>

        <section v-if="selectedMetric" class="cb-card" style="margin-top: 12px">
          <div class="cb-card-head">
            <h3 class="cb-card-title">指标数据点 · {{ selectedMetric.metric_code }}</h3>
            <div>
              <el-button size="small" @click="loadPoints" :loading="loadingPoints">刷新</el-button>
              <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" size="small" type="primary" @click="syncMetric" :loading="syncing">手动同步</el-button>
            </div>
          </div>
          <div class="cb-card-body">
            <div class="cb-hint info" style="margin-bottom: 10px">
              手动同步会按已启用的数据绑定真实取数；取不到就一条都不写。
            </div>
            <el-table :data="points" size="small" v-loading="loadingPoints">
              <el-table-column prop="point_date" label="日期" width="130" />
              <el-table-column prop="value" label="值" align="right" min-width="120" />
              <el-table-column prop="source" label="来源" width="140" />
            </el-table>
            <el-empty v-if="!loadingPoints && points.length === 0" description="暂无数据点。可在下方手动录入，或配置数据绑定后同步。" />
          </div>
        </section>
      </el-tab-pane>

      <!-- ───────────────────────── 数据绑定 ───────────────────────── -->
      <el-tab-pane label="数据绑定" name="bindings">
        <section class="cb-card">
          <div class="cb-card-head">
            <h3 class="cb-card-title">接入方式</h3>
          </div>
          <div class="cb-card-body">
            <div class="cb-hint info" style="margin-bottom: 10px">
              REST 填写外部接口地址；MCP 需要 MCP 客户端（当前未接入，调用会明确报错）；SIMULATION 指向下方的模拟应用编码。
            </div>
            <el-form :inline="true" class="cb-form">
              <el-form-item label="指标代码">
                <el-select v-model="bindingForm.metric_code" filterable allow-create style="width: 190px">
                  <el-option v-for="m in metrics" :key="m.metric_code" :label="`${m.metric_code} · ${m.metric_name}`" :value="m.metric_code" />
                </el-select>
              </el-form-item>
              <el-form-item label="模式">
                <el-select v-model="bindingForm.mode" style="width: 130px">
                  <el-option label="REST" value="REST" />
                  <el-option label="MCP" value="MCP" />
                  <el-option label="SIMULATION" value="SIMULATION" />
                </el-select>
              </el-form-item>
              <el-form-item label="地址 / 应用编码">
                <el-input v-model="bindingForm.endpoint" style="width: 260px" placeholder="https://… 或 sim-code" />
              </el-form-item>
              <el-form-item label="取值路径">
                <el-input v-model="bindingForm.response_path" style="width: 150px" placeholder="data.items" />
              </el-form-item>
              <el-form-item label="定时(cron)">
                <el-input v-model="bindingForm.schedule" style="width: 140px" placeholder="*/30 * * * *" />
              </el-form-item>
              <el-form-item>
                <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" type="primary" size="small" @click="saveBinding" :loading="savingBinding">保存绑定</el-button>
              </el-form-item>
            </el-form>
          </div>
        </section>

        <section class="cb-card" style="margin-top: 12px">
          <div class="cb-card-head">
            <h3 class="cb-card-title">已有绑定</h3>
            <el-button size="small" @click="loadBindings" :loading="loadingBindings">刷新</el-button>
          </div>
          <div class="cb-card-body tight">
            <el-table :data="bindings" size="small" v-loading="loadingBindings">
              <el-table-column prop="metric_code" label="指标代码" width="160" />
              <el-table-column prop="mode" label="模式" width="110" />
              <el-table-column prop="endpoint" label="地址 / 应用编码" min-width="220" show-overflow-tooltip />
              <el-table-column prop="response_path" label="取值路径" width="130" />
              <el-table-column prop="schedule" label="定时" width="130" />
              <el-table-column label="启用" width="80" align="center">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.enabled ? 'success' : 'info'">{{ row.enabled ? '是' : '否' }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="90" align="right">
                <template #default="{ row }">
                  <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" link size="small" type="danger" @click="removeBinding(row)">删除</el-button>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </section>
      </el-tab-pane>

      <!-- ───────────────────────── 指标同步清单 ───────────────────────── -->
      <el-tab-pane label="同步清单" name="sync">
        <section class="cb-card">
          <div class="cb-card-head">
            <h3 class="cb-card-title">指标同步清单</h3>
            <el-button size="small" @click="loadSyncList" :loading="loadingSync">刷新</el-button>
          </div>
          <div class="cb-card-body tight">
            <div class="cb-hint info" style="margin-bottom: 10px">
              状态只反映真实同步记录：没有绑定或从未同步的指标不会显示成「已同步」。
            </div>
            <el-table :data="syncList" size="small" v-loading="loadingSync">
              <el-table-column prop="metric_code" label="指标" width="150" show-overflow-tooltip />
              <el-table-column prop="platform_code" label="平台" width="110" />
              <el-table-column label="最新值" width="110" align="right">
                <template #default="{ row }">
                  <span v-if="row.latest_value !== null && row.latest_value !== undefined">
                    {{ row.latest_value }} {{ row.unit || '' }}
                  </span>
                  <span v-else class="cb-muted">—</span>
                </template>
              </el-table-column>
              <el-table-column prop="latest_date" label="数据日期" width="110">
                <template #default="{ row }">{{ row.latest_date || '—' }}</template>
              </el-table-column>
              <el-table-column label="状态" width="100" align="center">
                <template #default="{ row }">
                  <el-tag size="small"
                          :type="row.status === 'SYNCED' ? 'success' : row.status === 'NOT_BOUND' ? 'info' : 'warning'">
                    {{ row.status === 'SYNCED' ? '已同步' : row.status === 'NOT_BOUND' ? '未绑定' : '未同步' }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="接入方式" width="130">
                <template #default="{ row }">
                  <span v-if="row.modes && row.modes.length">{{ row.modes.join(' / ') }}</span>
                  <span v-else class="cb-muted">—</span>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </section>
      </el-tab-pane>

      <!-- ───────────────────────── 训练 SQL ───────────────────────── -->
      <el-tab-pane label="训练 SQL" name="trained">
        <section class="cb-card">
          <div class="cb-card-head">
            <h3 class="cb-card-title">训练 SQL 样例</h3>
            <div>
              <el-button size="small" @click="loadTrained" :loading="loadingTrained">刷新</el-button>
              <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" size="small" type="primary" @click="openTrainedForm()">新增样例</el-button>
            </div>
          </div>
          <div class="cb-card-body">
            <div class="cb-hint info" style="margin-bottom: 10px">
              问数时确定性规则优先；只有规则覆盖不到的问题才用训练样例匹配。保存前 SQL 必须通过只读校验（写操作会被拒绝）。
            </div>
            <el-form :inline="true" class="cb-form">
              <el-form-item label="试跑问题">
                <el-input v-model="trainedProbe" style="width: 280px"
                          placeholder="输入一个问题，看是否命中训练分支" />
              </el-form-item>
              <el-form-item>
                <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" size="small" @click="runTrained" :loading="runningTrained">试跑</el-button>
              </el-form-item>
            </el-form>
            <el-alert v-if="trainedProbeResult" :type="trainedProbeResult.success ? 'success' : 'warning'"
                      :closable="false" show-icon style="margin-bottom: 10px">
              <template #title>
                {{ trainedProbeResult.matched
                   ? `命中样例 #${trainedProbeResult.example_id}（相似度 ${trainedProbeResult.score}）：${trainedProbeResult.reason || ''}`
                   : `未命中：${trainedProbeResult.reason || ''}` }}
              </template>
            </el-alert>
            <pre v-if="trainedProbeResult?.sql" class="cb-pre">{{ trainedProbeResult.sql }}</pre>
          </div>
        </section>

        <section class="cb-card" style="margin-top: 12px">
          <div class="cb-card-head"><h3 class="cb-card-title">样例清单</h3></div>
          <div class="cb-card-body tight">
            <el-table :data="trainedList" size="small" v-loading="loadingTrained">
              <el-table-column prop="question" label="问题" min-width="200" show-overflow-tooltip />
              <el-table-column prop="chart_type" label="图表" width="90" />
              <el-table-column label="启用" width="80" align="center">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.is_active ? 'success' : 'info'">{{ row.is_active ? '是' : '否' }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="140" align="right">
                <template #default="{ row }">
                  <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" link size="small" @click="openTrainedForm(row)">编辑</el-button>
                  <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" link size="small" type="danger" @click="removeTrained(row)">删除</el-button>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </section>
      </el-tab-pane>

      <!-- ───────────────────────── 模拟应用 ───────────────────────── -->
      <el-tab-pane label="模拟应用" name="simulations">
        <section class="cb-card">
          <div class="cb-card-head">
            <h3 class="cb-card-title">模拟应用系统</h3>
            <div>
              <el-button size="small" @click="loadSimulations" :loading="loadingSimulations">刷新</el-button>
              <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" size="small" type="primary" @click="openSimulationForm()">新建模拟应用</el-button>
            </div>
          </div>
          <div class="cb-card-body tight">
            <el-table :data="simulations" size="small" v-loading="loadingSimulations">
              <el-table-column prop="app_code" label="应用编码" width="170" />
              <el-table-column prop="name" label="名称" min-width="150" />
              <el-table-column prop="return_mode" label="返回模式" width="110" />
              <el-table-column label="启用" width="80" align="center">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.enabled ? 'success' : 'info'">{{ row.enabled ? '是' : '否' }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="150" align="right">
                <template #default="{ row }">
                  <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" link size="small" @click="openSimulationForm(row)">编辑</el-button>
                  <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" link size="small" @click="testSimulation(row)">测试</el-button>
                  <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" link size="small" type="danger" @click="removeSimulation(row)">删除</el-button>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </section>

        <section v-if="simulationResult" class="cb-card" style="margin-top: 12px">
          <div class="cb-card-head"><h3 class="cb-card-title">测试返回 · {{ simulationResult.app_code }}</h3></div>
          <div class="cb-card-body">
            <div class="cb-hint info" style="margin-bottom: 10px">{{ simulationResult.note }}</div>
            <pre class="cb-pre">{{ JSON.stringify(simulationResult.raw_response, null, 2) }}</pre>
          </div>
        </section>
      </el-tab-pane>
    </el-tabs>

    <!-- 指标编辑弹窗 -->
    <el-dialog v-model="metricDialog" :title="metricForm.id ? '编辑指标' : '新建指标'" width="520px">
      <el-form :model="metricForm" label-width="92px">
        <el-form-item label="指标代码">
          <el-input v-model="metricForm.metric_code" :disabled="!!metricForm.id" placeholder="如 amazon_gmv_daily" />
        </el-form-item>
        <el-form-item label="指标名称"><el-input v-model="metricForm.metric_name" /></el-form-item>
        <el-form-item label="说明"><el-input v-model="metricForm.description" type="textarea" :rows="2" /></el-form-item>
        <el-form-item label="口径公式"><el-input v-model="metricForm.formula" placeholder="如 sum(paid_amount)" /></el-form-item>
        <el-form-item label="平台"><el-input v-model="metricForm.platform_code" placeholder="如 AMAZON_US" /></el-form-item>
        <el-form-item label="单位"><el-input v-model="metricForm.unit" style="width: 160px" /></el-form-item>
        <el-form-item label="展示规则">
          <el-input v-model="displayRuleText" type="textarea" :rows="2" placeholder='JSON，如 {"format":"number","decimals":2}' />
        </el-form-item>
        <el-form-item label="启用"><el-switch v-model="metricForm.is_active" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="metricDialog = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" size="small" type="primary" @click="saveMetric" :loading="savingMetric">保存</el-button>
      </template>
    </el-dialog>

    <!-- 训练样例编辑弹窗 -->
    <el-dialog v-model="trainedDialog" :title="trainedForm.id ? '编辑训练样例' : '新增训练样例'" width="620px">
      <el-form :model="trainedForm" label-width="92px">
        <el-form-item label="问题">
          <el-input v-model="trainedForm.question" placeholder="例如：近7天虾皮销量" />
        </el-form-item>
        <el-form-item label="只读 SQL">
          <el-input v-model="trainedForm.sql" type="textarea" :rows="6"
                    placeholder="SELECT ... FROM orders o WHERE o.org_id = :org_id ..." />
          <div class="cb-muted" style="margin-top: 4px">
            必须以 SELECT/WITH 开头、只引用白名单表、含 org_id 条件；否则保存会被拒绝。
          </div>
        </el-form-item>
        <el-form-item label="图表类型">
          <el-select v-model="trainedForm.chart_type" style="width: 160px">
            <el-option label="table 表格" value="table" />
            <el-option label="metric 指标" value="metric" />
            <el-option label="bar 柱状" value="bar" />
            <el-option label="line 折线" value="line" />
            <el-option label="pie 饼图" value="pie" />
          </el-select>
        </el-form-item>
        <el-form-item label="启用"><el-switch v-model="trainedForm.is_active" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="trainedDialog = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" size="small" type="primary" @click="saveTrained" :loading="savingTrained">保存</el-button>
      </template>
    </el-dialog>

    <!-- 模拟应用编辑弹窗 -->
    <el-dialog v-model="simulationDialog" :title="simulationForm.app_code ? '编辑模拟应用' : '新建模拟应用'" width="560px">
      <el-form :model="simulationForm" label-width="92px">
        <el-form-item label="应用编码"><el-input v-model="simulationForm.app_code" placeholder="如 sim-amazon-orders" /></el-form-item>
        <el-form-item label="名称"><el-input v-model="simulationForm.name" /></el-form-item>
        <el-form-item label="说明"><el-input v-model="simulationForm.description" type="textarea" :rows="2" /></el-form-item>
        <el-form-item label="返回模式">
          <el-select v-model="simulationForm.return_mode" style="width: 160px">
            <el-option label="STATIC 静态" value="STATIC" />
            <el-option label="TEMPLATE 模板" value="TEMPLATE" />
          </el-select>
        </el-form-item>
        <el-form-item label="返回值">
          <el-input v-model="simulationPayloadText" type="textarea" :rows="6"
                    placeholder='JSON，如 [{"date":"2026-01-01","value":10}]' />
          <div class="cb-muted" style="margin-top: 4px">必填。留空会被拒绝保存 —— 模拟应用不允许“无返回值”。</div>
        </el-form-item>
        <el-form-item label="启用"><el-switch v-model="simulationForm.enabled" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="simulationDialog = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/bi/metrics', 'manage-metrics')" size="small" type="primary" @click="saveSimulation" :loading="savingSimulation">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { biApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const tab = ref('metrics')

const metrics = ref<any[]>([])
const selectedMetric = ref<any>(null)
const points = ref<any[]>([])
const bindings = ref<any[]>([])
const simulations = ref<any[]>([])
const simulationResult = ref<any>(null)

const loadingMetrics = ref(false)
const loadingPoints = ref(false)
const loadingBindings = ref(false)
const loadingSimulations = ref(false)
const savingMetric = ref(false)
const savingBinding = ref(false)
const savingSimulation = ref(false)
const syncing = ref(false)

const metricDialog = ref(false)
const metricForm = reactive<any>({
  id: null, metric_code: '', metric_name: '', description: '', formula: '',
  unit: '', platform_code: '', is_active: true, display_rule: null
})
const displayRuleText = ref('')

const bindingForm = reactive<any>({
  metric_code: '', mode: 'REST', endpoint: '', method: 'GET',
  response_path: '', schedule: '', enabled: true
})

const syncList = ref<any[]>([])
const loadingSync = ref(false)
const trainedList = ref<any[]>([])
const loadingTrained = ref(false)
const runningTrained = ref(false)
const savingTrained = ref(false)
const trainedDialog = ref(false)
const trainedForm = reactive<any>({ id: null, question: '', sql: '', chart_type: 'table', is_active: true })
const trainedProbe = ref('')
const trainedProbeResult = ref<any>(null)

const simulationDialog = ref(false)
const simulationForm = reactive<any>({
  app_code: '', name: '', description: '', return_mode: 'STATIC', enabled: true
})
const simulationPayloadText = ref('')

async function loadMetrics() {
  loadingMetrics.value = true
  try {
    metrics.value = await biApi.metrics()
    if (!bindingForm.metric_code && metrics.value.length) {
      bindingForm.metric_code = metrics.value[0].metric_code
    }
  } finally {
    loadingMetrics.value = false
  }
}

async function loadPoints() {
  if (!selectedMetric.value) return
  loadingPoints.value = true
  try {
    points.value = await biApi.metricPoints(selectedMetric.value.metric_code)
  } finally {
    loadingPoints.value = false
  }
}

async function loadBindings() {
  loadingBindings.value = true
  try {
    bindings.value = bindingForm.metric_code
      ? await biApi.metricBindings(bindingForm.metric_code)
      : []
  } finally {
    loadingBindings.value = false
  }
}

async function loadSimulations() {
  loadingSimulations.value = true
  try {
    simulations.value = await biApi.simulations()
  } finally {
    loadingSimulations.value = false
  }
}

function openMetricForm(row?: any) {
  if (row) {
    Object.assign(metricForm, {
      id: row.id, metric_code: row.metric_code, metric_name: row.metric_name,
      description: row.description || '', formula: row.formula || '',
      unit: row.unit || '', platform_code: row.platform_code || '',
      is_active: !!row.is_active, display_rule: row.display_rule || null
    })
    displayRuleText.value = row.display_rule ? JSON.stringify(row.display_rule, null, 2) : ''
  } else {
    Object.assign(metricForm, {
      id: null, metric_code: '', metric_name: '', description: '', formula: '',
      unit: '', platform_code: '', is_active: true, display_rule: null
    })
    displayRuleText.value = ''
  }
  metricDialog.value = true
}

async function saveMetric() {
  if (!metricForm.metric_code || !metricForm.metric_name) {
    ElMessage.warning('指标代码与指标名称必填')
    return
  }
  let display_rule: any = null
  if (displayRuleText.value.trim()) {
    try {
      display_rule = JSON.parse(displayRuleText.value)
    } catch {
      ElMessage.error('展示规则不是合法 JSON')
      return
    }
  }
  savingMetric.value = true
  try {
    const body = {
      metric_code: metricForm.metric_code, metric_name: metricForm.metric_name,
      description: metricForm.description || null, formula: metricForm.formula || null,
      unit: metricForm.unit || null, platform_code: metricForm.platform_code || null,
      display_rule, is_active: metricForm.is_active
    }
    if (metricForm.id) await biApi.updateMetric(metricForm.metric_code, body)
    else await biApi.createMetric(body)
    ElMessage.success('指标已保存')
    metricDialog.value = false
    await loadMetrics()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败')
  } finally {
    savingMetric.value = false
  }
}

async function removeMetric(row: any) {
  try {
    await ElMessageBox.confirm(`确认删除指标 ${row.metric_code}？其绑定与数据点会一并删除。`, '删除确认', { type: 'warning' })
  } catch { return }
  await biApi.deleteMetric(row.metric_code)
  ElMessage.success('已删除')
  if (selectedMetric.value?.metric_code === row.metric_code) {
    selectedMetric.value = null
    points.value = []
  }
  await loadMetrics()
}

function openBindings(row: any) {
  bindingForm.metric_code = row.metric_code
  tab.value = 'bindings'
  loadBindings()
}

async function saveBinding() {
  if (!bindingForm.metric_code) {
    ElMessage.warning('请先选择指标')
    return
  }
  savingBinding.value = true
  try {
    await biApi.saveMetricBinding(bindingForm.metric_code, {
      mode: bindingForm.mode, endpoint: bindingForm.endpoint || null,
      method: bindingForm.method, response_path: bindingForm.response_path || null,
      schedule: bindingForm.schedule || null, enabled: bindingForm.enabled
    })
    ElMessage.success('绑定已保存')
    await loadBindings()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败')
  } finally {
    savingBinding.value = false
  }
}

async function removeBinding(row: any) {
  await biApi.deleteMetricBinding(row.id)
  ElMessage.success('已删除')
  await loadBindings()
}

async function syncMetric() {
  if (!selectedMetric.value) return
  syncing.value = true
  try {
    const res: any = await biApi.syncMetric(selectedMetric.value.metric_code)
    ElMessage.success(`同步完成，写入 ${res?.written ?? 0} 个数据点`)
    await loadPoints()
  } catch (e: any) {
    ElMessage.error(e?.message || '同步失败')
  } finally {
    syncing.value = false
  }
}

async function loadSyncList() {
  loadingSync.value = true
  try {
    syncList.value = await biApi.metricSyncList()
  } catch {
    syncList.value = []
  } finally {
    loadingSync.value = false
  }
}

async function loadTrained() {
  loadingTrained.value = true
  try {
    trainedList.value = await biApi.trainedSqls()
  } catch {
    trainedList.value = []
  } finally {
    loadingTrained.value = false
  }
}

function openTrainedForm(row?: any) {
  if (row) {
    Object.assign(trainedForm, { id: row.id, question: row.question, sql: row.sql,
                                 chart_type: row.chart_type || 'table', is_active: !!row.is_active })
  } else {
    Object.assign(trainedForm, { id: null, question: '', sql: '', chart_type: 'table', is_active: true })
  }
  trainedDialog.value = true
}

async function saveTrained() {
  if (!trainedForm.question.trim() || !trainedForm.sql.trim()) {
    ElMessage.warning('问题与 SQL 必填')
    return
  }
  savingTrained.value = true
  try {
    const body = { question: trainedForm.question.trim(), sql: trainedForm.sql.trim(),
                   chart_type: trainedForm.chart_type, is_active: trainedForm.is_active }
    if (trainedForm.id) await biApi.updateTrainedSql(trainedForm.id, body)
    else await biApi.createTrainedSql(body)
    ElMessage.success('训练样例已保存')
    trainedDialog.value = false
    await loadTrained()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败（SQL 可能未通过只读校验）')
  } finally {
    savingTrained.value = false
  }
}

async function removeTrained(row: any) {
  try {
    await ElMessageBox.confirm('确认删除该训练样例？', '删除确认', { type: 'warning' })
  } catch { return }
  await biApi.deleteTrainedSql(row.id)
  ElMessage.success('已删除')
  await loadTrained()
}

async function runTrained() {
  if (!trainedProbe.value.trim()) { ElMessage.warning('请输入问题'); return }
  runningTrained.value = true
  try {
    trainedProbeResult.value = await biApi.runTrainedSql(trainedProbe.value.trim())
  } catch (e: any) {
    ElMessage.error(e?.message || '试跑失败')
  } finally {
    runningTrained.value = false
  }
}

function openSimulationForm(row?: any) {
  if (row) {
    Object.assign(simulationForm, {
      app_code: row.app_code, name: row.name || '', description: row.description || '',
      return_mode: row.return_mode || 'STATIC', enabled: !!row.enabled
    })
    simulationPayloadText.value = JSON.stringify(row.response_payload ?? {}, null, 2)
  } else {
    Object.assign(simulationForm, {
      app_code: '', name: '', description: '', return_mode: 'STATIC', enabled: true
    })
    simulationPayloadText.value = ''
  }
  simulationDialog.value = true
}

async function saveSimulation() {
  if (!simulationForm.app_code) {
    ElMessage.warning('应用编码必填')
    return
  }
  if (!simulationPayloadText.value.trim()) {
    ElMessage.warning('返回值必填：模拟应用不允许空响应')
    return
  }
  let payload: any
  try {
    payload = JSON.parse(simulationPayloadText.value)
  } catch {
    ElMessage.error('返回值不是合法 JSON')
    return
  }
  savingSimulation.value = true
  try {
    await biApi.saveSimulation({
      app_code: simulationForm.app_code, name: simulationForm.name || null,
      description: simulationForm.description || null,
      return_mode: simulationForm.return_mode, response_payload: payload,
      enabled: simulationForm.enabled
    })
    ElMessage.success('模拟应用已保存')
    simulationDialog.value = false
    await loadSimulations()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败')
  } finally {
    savingSimulation.value = false
  }
}

async function testSimulation(row: any) {
  try {
    simulationResult.value = await biApi.testSimulation(row.app_code)
    ElMessage.success('测试完成')
  } catch (e: any) {
    ElMessage.error(e?.message || '测试失败')
  }
}

async function removeSimulation(row: any) {
  try {
    await ElMessageBox.confirm(`确认删除模拟应用 ${row.app_code}？`, '删除确认', { type: 'warning' })
  } catch { return }
  await biApi.deleteSimulation(row.app_code)
  ElMessage.success('已删除')
  await loadSimulations()
}

onMounted(async () => {
  await loadMetrics()
  await loadSimulations()
  await loadSyncList()
  await loadTrained()
})
</script>
