<template>
  <div>
    <PageHeader title="动态经营环境中心"
      description="数据源 → 报告解析 → 结构化事件 → 参数变更审批 → 影响范围重算 → 多情景模拟。预测值只能进旁路，未审批不参与正式测算。">
      <template #meta>
        <div class="flags">
          <el-tag size="small" type="warning">含测试数据</el-tag>
          <el-tag size="small" type="info">解析器：规则抽取（非大模型）</el-tag>
          <el-tag size="small" type="danger">可信度闸门 {{ (ov.credibility_gate || 0.6) .toFixed(2) }}</el-tag>
        </div>
      </template>
      <template #actions>
        <el-button v-permission="buttonPermissionCode('/product-selection/env', 'submit-risk-events')" size="small" @click="openUpload">上传分析报告</el-button>
        <el-button size="small" @click="reloadAll">刷新</el-button>
      </template>
    </PageHeader>

    <!-- 顶部指标 -->
    <div class="kpis">
      <div class="kpi"><div class="n">{{ ov.counts?.sources ?? '—' }}</div><div class="l">数据源</div>
        <div class="s">报告/公告 {{ ov.counts?.documents ?? 0 }} 份</div></div>
      <div class="kpi"><div class="n">{{ ov.counts?.events ?? '—' }}</div><div class="l">结构化事件</div>
        <div class="s">事实 {{ ov.counts?.events_actual ?? factCount }} · 预测 {{ ov.counts?.events_forecast_only ?? 0 }}</div></div>
      <div class="kpi warn"><div class="n">{{ ov.counts?.events_pending ?? eventsPending.length }}</div><div class="l">待确认事件</div>
        <div class="s">待人工确认或驳回</div></div>
      <div class="kpi warn"><div class="n">{{ ov.counts?.param_requests_pending ?? '—' }}</div><div class="l">待审批变更</div>
        <div class="s">其中被拦截 {{ ov.counts?.param_requests_blocked ?? 0 }}</div></div>
      <div class="kpi"><div class="n">{{ ov.counts?.params_active ?? '—' }}</div><div class="l">现行正式参数</div>
        <div class="s">旁路预测 {{ ov.counts?.params_forecast ?? 0 }}</div></div>
      <div class="kpi"><div class="n">{{ ov.counts?.recalc_tasks ?? '—' }}</div><div class="l">重算任务</div>
        <div class="s">最近跌破门槛 {{ ov.counts?.below_threshold_now ?? 0 }}</div></div>
      <div class="kpi"><div class="n">{{ ov.counts?.scenarios ?? '—' }}</div><div class="l">情景模拟</div>
        <div class="s">含蒙特卡洛试算</div></div>
      <div class="kpi danger"><div class="n">{{ (ov.credibility_gate || 0.6).toFixed(2) }}</div><div class="l">可信度闸门</div>
        <div class="s">低于此值只能进旁路</div></div>
    </div>

    <el-tabs v-model="tab" class="tabs">
      <!-- ---------------------------------------------------------------- 事件 -->
      <el-tab-pane label="环境事件" name="events">
        <div class="bar">
          <el-select v-model="fMarket" size="small" placeholder="站点" clearable style="width: 110px" @change="applyEventFilters">
            <el-option v-for="m in marketOptions" :key="m" :label="`站点 ${m}`" :value="m" /></el-select>
          <el-select v-model="fCategory" size="small" placeholder="类目" clearable style="width: 130px" @change="applyEventFilters">
            <el-option v-for="c in categoryOptions" :key="c" :label="c" :value="c" /></el-select>
          <el-select v-model="fType" size="small" placeholder="事件类型" clearable style="width: 130px" @change="applyEventFilters">
            <el-option v-for="t in ['LOGISTICS_RATE','SUPPLIER_PRICE','RAW_MATERIAL','FX','TARIFF','PLATFORM_FEE','TRANSIT_TIME','COMPETITION','TAX','CUSTOMS','IP_EVENT']"
              :key="t" :label="eventTypeLabel(t)" :value="t" /></el-select>
          <el-select v-model="fClaim" size="small" placeholder="声明性质" clearable style="width: 120px" @change="applyEventFilters">
            <el-option v-for="c in ['FACT','FORECAST','OPINION','UNVERIFIED']" :key="c" :label="claimLabel(c)" :value="c" /></el-select>
          <el-select v-model="fStatus" size="small" placeholder="状态" clearable style="width: 130px" @change="applyEventFilters">
            <el-option v-for="s in ['NEW','CONFIRMED','CONVERTED','APPLIED','FORECAST_ONLY','REJECTED']"
              :key="s" :label="statusLabel(s)" :value="s" /></el-select>
          <el-select v-model="fCred" size="small" placeholder="最低可信度" clearable style="width: 130px" @change="applyEventFilters">
            <el-option label="≥ 0.60 过闸门" :value="0.6" /><el-option label="≥ 0.80 高可信" :value="0.8" />
            <el-option label="< 0.60 仅旁路" :value="-1" /></el-select>
          <el-input v-model="fKeyword" size="small" clearable placeholder="关键词" style="width: 150px"
            @keyup.enter="applyEventFilters" @clear="applyEventFilters" />
          <el-radio-group v-model="eventView" size="small">
            <el-radio-button value="table">表格</el-radio-button>
            <el-radio-button value="timeline">时间轴</el-radio-button>
          </el-radio-group>
          <span class="muted">命中 {{ events.length }} 条 · 抽出的事件都是候选：事实要人工确认，预测/未证实只能进 FORECAST 层。</span>
        </div>
        <el-table v-if="eventView === 'table'" :data="events" size="small" border class="tbl">
          <el-table-column label="事件" min-width="220">
            <template #default="{ row }">
              <div class="obj">{{ row.object_name }}</div>
              <div class="quote">“{{ (row.change_text || '').slice(0, 60) }}…”</div>
            </template>
          </el-table-column>
          <el-table-column label="类型" width="110">
            <template #default="{ row }">
              <el-tag size="small" effect="plain" class="nowrap">{{ eventTypeLabel(row.event_type) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="幅度" width="105">
            <template #default="{ row }">
              <!-- 关税这类参数原文给的是「税率绝对值」，直接显示 7.5% → 25%，不把相对倍数当幅度 -->
              <span v-if="row.structured_payload?.value_semantics === 'ABS_RATE'">
                <span class="muted">{{ pct(row.structured_payload?.abs_old) }}</span> →
                <b class="up">{{ pct(row.structured_payload?.abs_new) }}</b>
              </span>
              <span v-else-if="row.change_pct" :class="row.change_pct > 0 ? 'up' : 'down'">
                {{ (row.change_pct * 100).toFixed(1) }}%
              </span>
              <span v-else class="muted">原文未给</span>
            </template>
          </el-table-column>
          <el-table-column label="声明性质" width="100">
            <template #default="{ row }">
              <el-tooltip :content="row.claim_evidence || ''" placement="top">
                <el-tag size="small" :type="claimType(row.claim_type)">{{ claimLabel(row.claim_type) }}</el-tag>
              </el-tooltip>
            </template>
          </el-table-column>
          <el-table-column label="可信度" width="85">
            <template #default="{ row }">
              <el-tooltip :content="row.credibility_basis || ''" placement="top">
                <span :class="(row.credibility || 0) >= 0.6 ? 'ok' : 'low'">{{ row.credibility?.toFixed(2) ?? '—' }}</span>
              </el-tooltip>
            </template>
          </el-table-column>
          <el-table-column label="范围" width="145">
            <template #default="{ row }">
              <div class="scope">{{ (row.apply_markets || []).join('/') || '未限定站点' }} · {{ (row.apply_categories || []).join('/') || '全类目' }}</div>
              <div class="muted">影响预筛 {{ row.affected_item_estimate ?? '—' }} 条</div>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{ row }"><el-tag size="small" :type="statusType(row.status)" effect="plain">{{ statusLabel(row.status) }}</el-tag></template>
          </el-table-column>
          <el-table-column label="操作" width="220" fixed="right">
            <template #default="{ row }">
              <el-button v-permission="buttonPermissionCode('/product-selection/env', 'view-risk-events')" link size="small" @click="showEvent(row)">详情</el-button>
              <el-button v-permission="buttonPermissionCode('/product-selection/env', 'submit-risk-events')" link size="small" @click="doRecalc(row)" :disabled="row.status === 'REJECTED'">影响试算</el-button>
              <el-button v-permission="buttonPermissionCode('/product-selection/env', 'submit-risk-events')" link size="small" @click="doPropose(row)"
                :disabled="!row.suggested_param_key || ['CONVERTED','APPLIED','FORECAST_ONLY','REJECTED'].includes(row.status)">生成变更申请</el-button>
            </template>
          </el-table-column>
        </el-table>

        <!-- 时间轴视图：按生效时间排，一眼看出「什么时候开始变」 -->
        <div v-else class="timeline">
          <div v-for="e in timelineEvents" :key="e.id" class="tl-row">
            <div class="tl-when">
              <b>{{ e.effective_from || '生效时间未给' }}</b>
              <span>{{ e.event_type ? eventTypeLabel(e.event_type) : '未分类' }}</span>
            </div>
            <div class="tl-dot" :class="e.claim_type === 'FACT' ? 'fact' : 'forecast'" />
            <div class="tl-body" @click="showEvent(e)">
              <div class="tl-title">
                {{ e.object_name }}
                <el-tag size="small" :type="claimType(e.claim_type)" effect="plain">{{ claimLabel(e.claim_type) }}</el-tag>
                <el-tag size="small" :type="statusType(e.status)" effect="plain">{{ statusLabel(e.status) }}</el-tag>
                <span class="tl-cred" :class="(e.credibility || 0) >= 0.6 ? 'ok' : 'low'">可信度 {{ e.credibility?.toFixed(2) }}</span>
              </div>
              <div class="tl-quote">{{ e.change_text }}</div>
              <div class="tl-scope">
                站点 {{ (e.apply_markets || []).join('/') || '未限定' }} ·
                类目 {{ (e.apply_categories || []).join('/') || '未限定' }} ·
                影响预筛 {{ e.affected_item_estimate ?? '—' }} 条
                <span v-if="e.verification_gaps?.length" class="low"> · 待核实 {{ e.verification_gaps.length }} 项</span>
              </div>
            </div>
          </div>
          <el-empty v-if="!timelineEvents.length" description="当前筛选下没有事件" :image-size="60" />
        </div>
      </el-tab-pane>

      <!-- ---------------------------------------------------------------- 参数与审批 -->
      <el-tab-pane label="参数与审批" name="params">
        <h4 class="sec">参数变更申请 <span class="muted">（AI 只能提建议；被拦截的只能落 FORECAST 层）</span></h4>
        <el-table :data="requests" size="small" border class="tbl">
          <el-table-column label="参数" width="150">
            <template #default="{ row }">
              <div>{{ labels[row.param_key] || row.param_key }}</div>
              <div class="muted">{{ row.scope?.asin || row.scope?.market || '全范围' }}</div>
            </template>
          </el-table-column>
          <el-table-column label="旧 → 新" width="170">
            <template #default="{ row }">
              <span class="muted">{{ fmt(row.old_value) }}</span> → <b>{{ fmt(row.proposed_value) }}</b>
              <el-tag size="small" :type="row.proposed_value_type === 'ACTUAL' ? 'success' : 'warning'" class="ml">
                {{ row.proposed_value_type }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="证据 / 拦截原因" min-width="260">
            <template #default="{ row }">
              <div class="ev">{{ row.evidence }}</div>
              <div v-if="row.blocked_reason" class="blocked">⛔ {{ row.blocked_reason }}</div>
            </template>
          </el-table-column>
          <el-table-column label="可信度" width="80">
            <template #default="{ row }">
              <span :class="(row.credibility || 0) >= 0.6 ? 'ok' : 'low'">{{ row.credibility?.toFixed(2) ?? '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="110">
            <template #default="{ row }">
              <el-tag size="small" :type="row.status === 'APPROVED' ? 'success' : row.status === 'REJECTED' ? 'info' : 'warning'" effect="plain">
                {{ reqStatus(row.status) }}
              </el-tag>
              <div v-if="row.decided_by_name" class="muted">{{ row.decided_by_name }}</div>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="150" fixed="right">
            <template #default="{ row }">
              <template v-if="row.status === 'PENDING'">
                <el-button v-permission="buttonPermissionCode('/product-selection/env', 'approve-risk-events')" link size="small" @click="doApprove(row)">审批</el-button>
                <el-button v-permission="buttonPermissionCode('/product-selection/env', 'approve-risk-events')" link size="small" @click="doReject(row)">驳回</el-button>
              </template>
              <span v-else class="muted">{{ (row.decision_note || '').slice(0, 20) }}</span>
            </template>
          </el-table-column>
        </el-table>

        <h4 class="sec">现行成本参数 <span class="muted">（按范围取最具体版本；取不到 = 未知，不按 0 算）</span></h4>
        <el-table :data="params" size="small" border class="tbl">
          <el-table-column label="参数" min-width="180">
            <template #default="{ row }">
              <div>{{ labels[row.param_key] || row.param_key }}</div>
              <div class="muted">{{ row.param_key }}</div>
            </template>
          </el-table-column>
          <el-table-column label="范围" width="200">
            <template #default="{ row }">
              <span class="scope">{{ scopeText(row) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="值" width="120">
            <template #default="{ row }"><b>{{ fmt(row.value) }}</b> <span class="muted">{{ row.unit || '' }}</span></template>
          </el-table-column>
          <el-table-column label="版本/类型" width="120">
            <template #default="{ row }">
              v{{ row.version }}
              <el-tag size="small" :type="row.value_type === 'ACTUAL' ? 'success' : 'warning'" effect="plain">{{ row.value_type }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="生效" width="150">
            <template #default="{ row }">{{ row.effective_from || '—' }} 起</template>
          </el-table-column>
          <el-table-column label="状态" width="110">
            <template #default="{ row }">
              <el-tag size="small" :type="row.is_current ? 'success' : 'info'" effect="plain">
                {{ row.is_current ? '现行' : row.approval_status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="110" fixed="right">
            <template #default="{ row }">
              <el-button link size="small" @click="showHistory(row)">版本历史</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- ---------------------------------------------------------------- 重算 -->
      <el-tab-pane label="重算任务" name="recalc">
        <div class="bar">
          <span class="muted">每个任务记录触发原因、影响范围、所用参数版本与逐条商品的利润率前后对比（只算命中范围的商品）。</span>
        </div>
        <el-table :data="tasks" size="small" border class="tbl">
          <el-table-column label="任务" width="85">
            <template #default="{ row }">#{{ row.id }}</template>
          </el-table-column>
          <el-table-column label="触发" width="125">
            <template #default="{ row }">
              <el-tag size="small" effect="plain" class="nowrap">{{ triggerLabel(row.trigger_type) }}</el-tag>
              <div v-if="row.trigger_event_id" class="muted">事件 #{{ row.trigger_event_id }}</div>
            </template>
          </el-table-column>
          <el-table-column label="原因" min-width="230" prop="reason" />
          <el-table-column label="范围" width="190">
            <template #default="{ row }">
              <div class="scope">{{ taskScopeText(row.scope) }}</div>
            </template>
          </el-table-column>
          <el-table-column label="影响/跌破" width="105">
            <template #default="{ row }">
              {{ row.affected_item_count }} / <span class="low">{{ row.below_threshold_count }}</span>
            </template>
          </el-table-column>
          <el-table-column label="参数版本" width="165">
            <template #default="{ row }">
              <span class="muted">{{ paramVersionsText(row.param_versions) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="95">
            <template #default="{ row }">
              <el-tag size="small" :type="row.status === 'SUCCESS' ? 'success' : row.status === 'FAILED' ? 'danger' : 'warning'" effect="plain">
                {{ taskStatusLabel(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="95" fixed="right">
            <template #default="{ row }">
              <el-button link size="small" @click="showTask(row)">明细</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- ---------------------------------------------------------------- 情景 -->
      <el-tab-pane label="情景模拟" name="scenario">
        <div class="bar">
          <el-select v-model="scItem" size="small" filterable placeholder="选择商品" style="width: 320px">
            <el-option v-for="i in candidates" :key="i.id" :label="`${i.asin} ${i.title}`" :value="i.id" />
          </el-select>
          <el-button v-permission="buttonPermissionCode('/product-selection/env', 'submit-risk-events')" size="small" type="primary" :disabled="!scItem" @click="runScenario('BASE')">跑四情景</el-button>
          <el-button v-permission="buttonPermissionCode('/product-selection/env', 'submit-risk-events')" size="small" :disabled="!scItem" @click="runScenario('MONTE_CARLO')">蒙特卡洛 400 次</el-button>
          <span class="muted">模拟值，不是真实经营结果；缺项路径被排除而非填零。</span>
        </div>
        <div v-if="scenario" class="sc-wrap">
          <div class="sc-head">
            <b>{{ scenario.title }}</b>
            <el-tag size="small" type="danger" effect="plain">{{ scenario.value_type }}</el-tag>
            <el-tag size="small" type="info">{{ scenario.method }}</el-tag>
          </div>
          <el-table v-if="scenario.method !== 'MONTE_CARLO'" :data="scenarioRows" size="small" border>
            <el-table-column prop="name" label="情景" width="130">
              <template #default="{ row }"><b>{{ row.name }}</b></template>
            </el-table-column>
            <el-table-column prop="selling_price" label="售价" width="90" />
            <el-table-column prop="total_cost" label="总成本" width="90" />
            <el-table-column prop="gross_profit" label="毛利" width="90" />
            <el-table-column prop="margin" label="净利率" width="100">
              <template #default="{ row }">
                <span :class="row.passes_threshold ? 'ok' : 'low'">{{ row.margin === null ? '未知' : (row.margin * 100).toFixed(1) + '%' }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="risk_score" label="风险分" width="80" />
            <el-table-column prop="breakeven_price" label="盈亏平衡价" width="110" />
            <el-table-column prop="conclusion" label="结论" min-width="240" />
          </el-table>
          <div v-else class="mc">
            <div class="mc-item"><div class="n">{{ pct(scenario.results?.MONTE_CARLO?.margin_p10) }}</div><div class="l">P10</div></div>
            <div class="mc-item"><div class="n">{{ pct(scenario.results?.MONTE_CARLO?.margin_p50) }}</div><div class="l">P50</div></div>
            <div class="mc-item"><div class="n">{{ pct(scenario.results?.MONTE_CARLO?.margin_p90) }}</div><div class="l">P90</div></div>
            <div class="mc-item"><div class="n low">{{ pct(scenario.results?.MONTE_CARLO?.prob_below_threshold) }}</div><div class="l">跌破门槛概率</div></div>
            <p class="muted">{{ scenario.results?.MONTE_CARLO?.note }}</p>
          </div>
          <div class="unc">⚠ {{ scenario.uncertainty }}</div>
          <div class="muted">输入来源：{{ scenario.inputs_source }}</div>
        </div>
        <el-empty v-else description="选一个商品跑一次情景模拟" :image-size="70" />
      </el-tab-pane>

      <!-- ---------------------------------------------------------------- 策略 -->
      <el-tab-pane label="策略与评分" name="strategy">
        <div class="strat">
          <div v-for="s in strategies" :key="s.id" class="scard" :class="{ active: s.status === 'ACTIVE' }">
            <div class="sc-top">
              <b>{{ s.name }}</b>
              <el-tag size="small" :type="s.status === 'ACTIVE' ? 'success' : 'info'" effect="plain">{{ s.status }}</el-tag>
            </div>
            <div class="muted">{{ s.business_line === 'RND' ? '自研研发线' : '现有商品选品线' }} · v{{ s.version }} ·
              门槛 {{ (s.margin_threshold * 100).toFixed(0) }}%</div>
            <div class="weights">
              <span v-for="(w, k) in s.weights" :key="k">{{ weightLabel(String(k)) }} {{ (w * 100).toFixed(0) }}%</span>
            </div>
            <div class="muted">审批：{{ s.approved_by_name || '未审批' }} {{ s.change_note ? '· ' + s.change_note : '' }}</div>
          </div>
        </div>
        <div class="bar">
          <span class="muted">硬性阻断优先于综合分：利润不达标 / 成本缺项 / 合规 HIGH 一律 BLOCKED。</span>
        </div>
        <el-table :data="scores" size="small" border class="tbl">
          <el-table-column label="商品" min-width="200">
            <template #default="{ row }">
              <div>{{ row.title }}</div>
              <div class="muted">{{ row.asin }}</div>
            </template>
          </el-table-column>
          <el-table-column v-for="d in ['demand','competition','supply','compliance']" :key="d"
            :label="weightLabel(d)" width="110">
            <template #default="{ row }">
              <el-tooltip :content="row.dimensions[d].note" placement="top">
                <span :class="row.dimensions[d].score === null ? 'muted' : ''">
                  {{ row.dimensions[d].score === null ? '未知' : row.dimensions[d].score }}
                </span>
              </el-tooltip>
            </template>
          </el-table-column>
          <el-table-column label="综合" width="110">
            <template #default="{ row }">
              <b>{{ row.composite === null ? '不给结论' : row.composite }}</b>
            </template>
          </el-table-column>
          <el-table-column label="结论" min-width="220">
            <template #default="{ row }">
              <el-tag size="small" :type="row.verdict === 'BLOCKED' ? 'danger' : row.verdict === 'PASS' ? 'success' : 'warning'" effect="plain">
                {{ row.verdict }}
              </el-tag>
              <div v-if="row.blocked_by.length" class="blocked">{{ row.blocked_by[0] }}</div>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <!-- 上传报告 -->
    <el-dialog v-model="uploadDlg" title="上传分析报告 / 公告" width="620px">
      <el-form label-width="90px" size="small">
        <el-form-item label="标题"><el-input v-model="form.title" /></el-form-item>
        <el-form-item label="数据源">
          <el-select v-model="form.source_id" clearable placeholder="选择数据源（影响可信度先验）" style="width: 100%">
            <el-option v-for="s in sources" :key="s.id" :label="`${s.name}（先验 ${s.credibility}）`" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="正文">
          <el-input v-model="form.raw_text" type="textarea" :rows="7"
            placeholder="粘贴报告/公告正文。规则抽取会识别变化对象、幅度、适用范围、生效时间，并区分事实/预测/观点/未证实。" />
        </el-form-item>
        <el-form-item label="统计期起"><el-date-picker v-model="form.period_start" type="date" value-format="YYYY-MM-DD" /></el-form-item>
        <el-form-item label="统计期止"><el-date-picker v-model="form.period_end" type="date" value-format="YYYY-MM-DD" /></el-form-item>
      </el-form>
      <el-alert type="info" :closable="false" show-icon
        title="解析出的事件都是候选，需人工确认；预测/未证实信息不会改正式参数。" />
      <template #footer>
        <el-button @click="uploadDlg = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/product-selection/env', 'submit-risk-events')" type="primary" :loading="uploading" @click="submitUpload">解析并入库</el-button>
      </template>
    </el-dialog>

    <!-- 事件详情 -->
    <el-drawer v-model="eventDlg" title="事件详情" size="46%">
      <template v-if="curEvent">
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item label="变化对象">{{ curEvent.object_name }}</el-descriptions-item>
          <el-descriptions-item label="原文摘录">{{ curEvent.change_text }}</el-descriptions-item>
          <el-descriptions-item label="声明性质">
            {{ claimLabel(curEvent.claim_type) }}（{{ curEvent.claim_evidence }}）
          </el-descriptions-item>
          <el-descriptions-item label="可信度">
            {{ curEvent.credibility }}（{{ curEvent.credibility_basis }}）
          </el-descriptions-item>
          <el-descriptions-item label="交叉验证">
            {{ curEvent.cross_verified ? '已通过' : '未通过' }} · {{ curEvent.cross_check_note }}
          </el-descriptions-item>
          <el-descriptions-item label="适用范围">
            站点 {{ (curEvent.apply_markets || []).join('/') || '未限定' }} ·
            类目 {{ (curEvent.apply_categories || []).join('/') || '未限定' }} ·
            渠道 {{ (curEvent.apply_channels || []).join('/') || '未限定' }}
          </el-descriptions-item>
          <el-descriptions-item label="生效时间">{{ curEvent.effective_from || '原文未给' }}</el-descriptions-item>
          <el-descriptions-item label="影响判断">{{ curEvent.impact_level }} · {{ curEvent.impact_note }}</el-descriptions-item>
          <el-descriptions-item label="建议参数">{{ curEvent.suggested_param_key || '无可映射成本参数' }}</el-descriptions-item>
        </el-descriptions>
        <div class="drawer-actions" v-if="curEvent.status === 'NEW'">
          <el-input v-model="note" size="small" placeholder="确认事实或驳回的理由（必填）" style="flex: 1" />
          <el-button v-permission="buttonPermissionCode('/product-selection/env', 'submit-risk-events')" size="small" type="primary" @click="doConfirm">确认事实</el-button>
          <el-button v-permission="buttonPermissionCode('/product-selection/env', 'submit-risk-events')" size="small" @click="doRejectEvent">驳回</el-button>
        </div>
      </template>
    </el-drawer>

    <!-- 参数版本历史 -->
    <el-drawer v-model="histDlg" :title="`参数版本历史 · ${histKey}`" size="46%">
      <el-table :data="history" size="small" border>
        <el-table-column prop="version" label="版本" width="70" />
        <el-table-column label="变更" width="150">
          <template #default="{ row }">{{ fmt(row.old_value) }} → <b>{{ fmt(row.new_value) }}</b></template>
        </el-table-column>
        <el-table-column prop="reason" label="理由" min-width="180" />
        <el-table-column prop="approver_name" label="审批人" width="100" />
        <el-table-column prop="approved_at" label="时间" width="170" />
      </el-table>
    </el-drawer>

    <!-- 重算明细 -->
    <el-dialog v-model="taskDlg" title="重算明细" width="1000px">
      <template v-if="curTask">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="原因">{{ curTask.reason }}</el-descriptions-item>
          <el-descriptions-item label="参数版本">{{ paramVersionsText(curTask.param_versions, true) }}</el-descriptions-item>
          <el-descriptions-item label="影响">{{ curTask.affected_item_count }} 条</el-descriptions-item>
          <el-descriptions-item label="跌破门槛">{{ curTask.below_threshold_count }} 条</el-descriptions-item>
        </el-descriptions>
        <el-table :data="curTask.items || []" size="small" border max-height="420" class="tbl">
          <el-table-column label="商品" width="110">
            <template #default="{ row }">{{ row.asin || ('#' + row.item_id) }}</template>
          </el-table-column>
          <el-table-column label="商品" min-width="170">
            <template #default="{ row }">{{ (row.title || '').slice(0, 16) }}</template>
          </el-table-column>
          <el-table-column label="净利率 前 → 后" width="170">
            <template #default="{ row }">
              {{ pf(row.old_margin) }} → <b :class="row.crossed_down ? 'low' : 'ok'">{{ pf(row.new_margin) }}</b>
            </template>
          </el-table-column>
          <el-table-column prop="rank_change" label="排名变化" width="100">
            <template #default="{ row }">{{ row.rank_change === null ? '—' : (row.rank_change > 0 ? `↑${row.rank_change}` : `↓${-row.rank_change}`) }}</template>
          </el-table-column>
          <el-table-column label="结论" width="120">
            <template #default="{ row }">
              <el-tag v-if="row.crossed_down" size="small" type="danger" effect="plain">跌破门槛</el-tag>
              <el-tag v-else-if="row.new_passes" size="small" type="success" effect="plain">仍达标</el-tag>
              <el-tag v-else size="small" type="info" effect="plain">不达标</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="缺项" min-width="150">
            <template #default="{ row }"><span class="muted">{{ (row.new_missing_inputs || []).join(',') || '—' }}</span></template>
          </el-table-column>
        </el-table>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { envApi, selectionApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'

const tab = ref('events')
const ov = ref<any>({})
const sources = ref<any[]>([])
const events = ref<any[]>([])
const requests = ref<any[]>([])
const params = ref<any[]>([])
const tasks = ref<any[]>([])
const strategies = ref<any[]>([])
const scores = ref<any[]>([])
const labels = ref<any>({})
const candidates = ref<any[]>([])
const scenario = ref<any>(null)
const scItem = ref<number | null>(null)

const fClaim = ref('')
const fStatus = ref('')
const fMarket = ref('')
const fCategory = ref('')
const fType = ref('')
const fCred = ref<any>('')
const fKeyword = ref('')
const eventView = ref<'table' | 'timeline'>('table')

const uniq = (arr: any[]) => Array.from(new Set(arr.filter(Boolean))) as string[]
const marketOptions = computed(() => uniq(events.value.flatMap((e) => e.apply_markets || [])))
const categoryOptions = computed(() => uniq(events.value.flatMap((e) => e.apply_categories || [])))
const eventsPending = computed(() => events.value.filter((e) => ['NEW', 'CONFIRMED'].includes(e.status)))
const factCount = computed(() => events.value.filter((e) => e.claim_type === 'FACT').length)
const timelineEvents = computed(() => [...events.value].sort((a, b) =>
  String(a.effective_from || '9999').localeCompare(String(b.effective_from || '9999'))))

const uploadDlg = ref(false)
const uploading = ref(false)
const form = ref<any>({ title: '新分析报告', source_id: null, raw_text: '', period_start: '', period_end: '' })

const eventDlg = ref(false)
const curEvent = ref<any>(null)
const note = ref('')

const histDlg = ref(false)
const histKey = ref('')
const history = ref<any[]>([])

const taskDlg = ref(false)
const curTask = ref<any>(null)

const claimLabel = (c: string) => (({ FACT: '事实', FORECAST: '预测', OPINION: '观点', UNVERIFIED: '未证实' } as any)[c] || c)
const claimType = (c: string) => (({ FACT: 'success', FORECAST: 'warning', OPINION: 'info', UNVERIFIED: 'danger' } as any)[c] || 'info')
const statusLabel = (s: string) => (({ NEW: '待确认', CONFIRMED: '已确认事实', CONVERTED: '已转变更', APPLIED: '已生效',
  FORECAST_ONLY: '仅旁路预测', REJECTED: '已驳回' } as any)[s] || s)
const statusType = (s: string) => (({ NEW: 'warning', CONFIRMED: 'success', APPLIED: 'success',
  FORECAST_ONLY: 'warning', REJECTED: 'info' } as any)[s] || 'info')
const eventTypeLabel = (t: string) => (({ LOGISTICS_RATE: '物流报价', SUPPLIER_PRICE: '供应商报价',
  SUPPLIER_QUOTE: '供应商报价', RAW_MATERIAL: '原材料', FX: '汇率', TARIFF: '关税政策',
  PLATFORM_FEE: '平台费用', TRANSIT_TIME: '航线时效', COMPETITION: '竞争',
  REGULATION: '法规限制', TAX: '税率口径', CUSTOMS: '清关要求', IP_EVENT: '知识产权',
  FREIGHT: '运价' } as any)[t] || t)
const reqStatus = (s: string) => (({ PENDING: '待审批', APPROVED: '已批准', REJECTED: '已驳回' } as any)[s] || s)
const triggerLabel = (t: string) => (({ EVENT: '事件触发', EVENT_RECALC: '事件触发', PARAM_APPROVED: '参数生效',
  APPROVED: '参数生效', MANUAL: '人工', STRATEGY: '策略变更' } as any)[t] || t)
const weightLabel = (k: string) => (({ demand: '市场需求', competition: '竞争力', supply: '供应链',
  compliance: '合规风险' } as any)[k] || k)
const fmt = (v: any) => (v === null || v === undefined ? '未知' : (typeof v === 'number' ? Number(v.toFixed(4)) : v))
const pf = (v: any) => (v === null || v === undefined ? '未知' : (v * 100).toFixed(1) + '%')
const pct = (v: any) => (v === null || v === undefined ? '—' : (v * 100).toFixed(1) + '%')
const taskStatusLabel = (s: string) => (({ SUCCESS: '已完成', RUNNING: '进行中', FAILED: '失败',
  QUEUED: '排队中', PARTIAL: '部分完成' } as any)[s] || s || '—')
const taskScopeText = (scope: any) => {
  if (!scope) return '全站点 · 全类目'
  const markets = scope.markets || (scope.scope === 'global' ? [] : [scope.scope]).filter(Boolean)
  const cats = scope.categories || []
  const extra = scope.category ? [scope.category] : cats
  return `${markets.length ? markets.join('/') : '全站点'} · ${extra.length ? extra.join('/') : '全类目'}`
}
const paramVersionsText = (v: any, withValue = false) => {
  if (!v) return '—'
  if (Array.isArray(v)) {
    return v.map((p: any) => `${p.param_key}@${p.version ?? '未审批'}${withValue ? '=' + p.value : ''}`).join('；') || '—'
  }
  return Object.entries(v).map(([k, ver]) => `${k}@v${ver}`).join('；') || '—'
}
const scopeText = (p: any) => {
  const bits = [
    p.asin ? `ASIN ${p.asin}` : null, p.country, p.market, p.category, p.channel, p.route,
  ].filter(Boolean)
  return bits.length ? bits.join(' · ') : '全范围（通配）'
}
const scenarioRows = computed(() => {
  const r = scenario.value?.results || {}
  return Object.entries(r).map(([name, v]: any) => ({ name, ...v }))
})

async function reloadAll() {
  ov.value = await envApi.overview()
  labels.value = await envApi.paramLabels()
  await Promise.all([loadEvents(), loadParams(), loadTasks(), loadStrategies(), loadSources()])
}
async function loadSources() { sources.value = (await envApi.sources()).items || [] }
async function loadEvents() {
  // 「< 0.60」用 max 语义表达：先取全量再本地筛，避免伪造后端参数
  const params: Record<string, any> = {
    claim_type: fClaim.value, status: fStatus.value, event_type: fType.value,
    market: fMarket.value, category: fCategory.value, keyword: fKeyword.value,
    min_credibility: typeof fCred.value === 'number' && fCred.value > 0 ? fCred.value : undefined,
  }
  let rows = (await envApi.events(params)).items || []
  if (fCred.value === -1) rows = rows.filter((e: any) => (e.credibility || 0) < 0.6)
  events.value = rows
}
function applyEventFilters() { loadEvents() }
async function loadParams() {
  params.value = (await envApi.params()).items || []
  requests.value = (await envApi.changeRequests()).items || []
}
async function loadTasks() { tasks.value = (await envApi.recalcTasks()).items || [] }
async function loadStrategies() {
  strategies.value = (await envApi.strategies()).items || []
  const sc = await envApi.score({ business_line: 'SELECTION', limit: 12 })
  scores.value = sc.results || []
}

function openUpload() { uploadDlg.value = true }
async function submitUpload() {
  if (!form.value.raw_text.trim()) { ElMessage.warning('请粘贴报告正文'); return }
  uploading.value = true
  try {
    const r = await envApi.uploadDocument(form.value)
    ElMessage.success(`解析完成：${r.events.length} 条候选事件${r.duplicated ? '（正文重复，已跳过）' : ''}`)
    uploadDlg.value = false
    await loadEvents(); await reloadAll()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail?.message || '解析失败')
  } finally { uploading.value = false }
}
function showEvent(row: any) { curEvent.value = row; note.value = ''; eventDlg.value = true }
async function doConfirm() {
  if (!note.value.trim()) { ElMessage.warning('请填写确认理由与证据出处'); return }
  try {
    await envApi.confirmEvent(curEvent.value.id, note.value)
    ElMessage.success('已确认为事实')
    eventDlg.value = false; await loadEvents()
  } catch (e: any) { ElMessage.error(e?.response?.data?.detail?.message || '确认失败') }
}
async function doRejectEvent() {
  if (!note.value.trim()) { ElMessage.warning('请填写驳回理由'); return }
  await envApi.rejectEvent(curEvent.value.id, note.value)
  ElMessage.success('已驳回')
  eventDlg.value = false; await loadEvents()
}
async function doRecalc(row: any) {
  const t = await envApi.recalcFromEvent(row.id)
  ElMessage.success(`影响试算完成：${t.affected_item_count} 条，跌破门槛 ${t.below_threshold_count} 条`)
  curTask.value = t; taskDlg.value = true
  await loadTasks()
}
async function doPropose(row: any) {
  try {
    const r = await envApi.proposeChange(row.id)
    ElMessage.success(`已生成变更申请 #${r.id}（${r.proposed_value_type}，待审批）`)
    tab.value = 'params'; await loadParams()
  } catch (e: any) { ElMessage.error(e?.response?.data?.detail?.message || '生成失败') }
}
async function doApprove(row: any) {
  const { value } = await ElMessageBox.prompt('审批理由（写入审计记录，必填）', `审批 #${row.id}`, {
    inputPlaceholder: '例如：与船公司报价单核对一致，批准按 +10.8% 更新头程',
  })
  try {
    const r = await envApi.approveChange(row.id, value)
    ElMessage.success(r.note || '已审批')
    await loadParams(); await loadTasks(); await reloadAll()
  } catch (e: any) { ElMessage.error(e?.response?.data?.detail?.message || '审批失败') }
}
async function doReject(row: any) {
  const { value } = await ElMessageBox.prompt('驳回理由（必填）', `驳回 #${row.id}`)
  try {
    await envApi.rejectChange(row.id, value)
    ElMessage.success('已驳回')
    await loadParams()
  } catch (e: any) { ElMessage.error(e?.response?.data?.detail?.message || '驳回失败') }
}
async function showHistory(row: any) {
  histKey.value = row.param_key
  history.value = (await envApi.paramHistory(row.param_key)).items || []
  histDlg.value = true
}
async function showTask(row: any) {
  curTask.value = await envApi.recalcTask(row.id)
  taskDlg.value = true
}
async function runScenario(method: string) {
  try {
    scenario.value = await envApi.runScenario({
      item_id: scItem.value, method, iterations: method === 'MONTE_CARLO' ? 400 : undefined, seed: 42,
    })
  } catch (e: any) { ElMessage.error(e?.response?.data?.detail?.message || '模拟失败') }
}

onMounted(async () => {
  await reloadAll()
  const r = await selectionApi.items({ bucket: 'CANDIDATE' })
  candidates.value = r.items || []
  if (candidates.value.length) scItem.value = candidates.value[0].id
  const s = await envApi.scenarios()
  if (s.items?.length) scenario.value = s.items[0]
})
</script>

<style scoped>
.flags { display: flex; gap: 6px; margin-top: 6px; flex-wrap: wrap; }
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 14px; }
@media (max-width: 1400px) { .kpis { grid-template-columns: repeat(3, 1fr); } }
.kpi { background: #fff; border: 1px solid #e9edf5; border-radius: 12px; padding: 10px 12px; }
.kpi .n { font-size: 22px; font-weight: 700; color: #1f2d3d; }
.kpi .l { font-size: 12px; color: #6b7a90; }
.kpi .s { font-size: 11px; color: #98a5b8; margin-top: 2px; }
.kpi.warn { border-color: #f6d9a8; background: #fffaf1; }
.tabs { background: #fff; border: 1px solid #e9edf5; border-radius: 12px; padding: 6px 14px 14px; }
.bar { display: flex; gap: 10px; align-items: center; margin: 6px 0 10px; flex-wrap: wrap; }
.muted { color: #8b98ab; font-size: 12px; }
.tbl { margin-bottom: 6px; }
.obj { font-weight: 600; font-size: 13px; }
.nowrap { white-space: nowrap; }
.quote { font-size: 11px; color: #8b98ab; margin-top: 2px; }
.scope { font-size: 12px; }
.up { color: #d9480f; font-weight: 600; }
.down { color: #2f9e44; font-weight: 600; }
.ok { color: #2f9e44; font-weight: 600; }
.low { color: #d6336c; font-weight: 600; }
.ev { font-size: 11.5px; color: #5b6b82; line-height: 1.5; }
.blocked { font-size: 11.5px; color: #b35c00; background: #fff6e6; border-radius: 6px; padding: 3px 6px; margin-top: 4px; }
.sec { margin: 14px 0 8px; font-size: 13px; font-weight: 700; color: #24344d; }
.ml { margin-left: 6px; }
.sc-wrap { border: 1px solid #e9edf5; border-radius: 10px; padding: 12px; }
.sc-head { display: flex; gap: 8px; align-items: center; margin-bottom: 10px; }
.unc { margin-top: 10px; background: #fff8e6; border: 1px solid #f7e2b0; color: #8a5a00;
  border-radius: 8px; padding: 8px 10px; font-size: 12px; }
.mc { display: flex; gap: 18px; flex-wrap: wrap; align-items: center; }
.mc-item { text-align: center; }
.mc-item .n { font-size: 20px; font-weight: 700; }
.mc-item .l { font-size: 11.5px; color: #8b98ab; }
.strat { display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; margin-bottom: 12px; }
.scard { border: 1px solid #e9edf5; border-radius: 12px; padding: 12px; background: #fcfdff; }
.scard.active { border-color: #9fd6a8; background: #f6fdf7; }
.sc-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; }
.weights { display: flex; gap: 10px; flex-wrap: wrap; font-size: 11.5px; color: #4a5b73; margin: 6px 0; }
.drawer-actions { display: flex; gap: 8px; margin-top: 12px; }
.kpi.danger { border-color: #f3c2c2; background: #fff6f6; }
.timeline { position: relative; padding: 6px 0 6px 4px; }
.tl-row { display: grid; grid-template-columns: 120px 18px minmax(0, 1fr); gap: 10px; align-items: start;
  padding-bottom: 14px; position: relative; }
.tl-row:not(:last-child) .tl-dot::after { content: ''; position: absolute; left: 8px; top: 16px;
  width: 1px; height: calc(100% - 6px); background: #e3e8f0; }
.tl-when { text-align: right; font-size: 11.5px; color: #6b7a90; }
.tl-when b { display: block; font-size: 12px; color: #24344d; }
.tl-dot { width: 9px; height: 9px; border-radius: 50%; margin-top: 4px; position: relative;
  background: #b9c4d6; }
.tl-dot.fact { background: #2f9e44; }
.tl-dot.forecast { background: #d9480f; }
.tl-body { border: 1px solid #e9edf5; border-radius: 10px; padding: 8px 10px; cursor: pointer; background: #fff; }
.tl-body:hover { border-color: #c3d3f0; box-shadow: 0 3px 10px rgba(30,60,120,.06); }
.tl-title { display: flex; align-items: center; gap: 6px; font-weight: 600; font-size: 13px; flex-wrap: wrap; }
.tl-cred { font-size: 11.5px; }
.tl-quote { font-size: 11.5px; color: #5b6b82; margin-top: 3px; }
.tl-scope { font-size: 11px; color: #8b98ab; margin-top: 4px; }
</style>
