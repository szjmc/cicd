<template>
  <div class="cb-page">
    <PageHeader title="商品选品与自研立项分析" description="研究档案/自研项目 → 需求、竞争、供应商、动态成本、商品风险五维证据 → 人工复核。来源可追溯，缺失信息保持未知；Agent 不替运营作最终决策。">
      <template #actions>
        <el-button size="small" @click="$router.push('/product-selection')">返回选品分析与测款</el-button>
        <el-button @click="profitVisible = true">利润测算器</el-button>
        <el-button v-permission="buttonPermissionCode('/product-selection', 'manage-research')" type="primary" @click="createVisible = true">新建研究档案</el-button>
      </template>
    </PageHeader>

    <el-alert v-if="profiles.some(p => p.data_source === 'MOCK' || p.data_source === 'TEST')"
      title="当前列表包含模拟或测试数据，仅供体验流程，不代表真实市场、销量或成本。请录入可核实的数据后再用于业务决策。"
      type="warning" :closable="false" show-icon style="margin-bottom: 14px" />
    <div class="kpi-row">
      <StatTile label="研究档案" :value="profiles.length" :sub="`${categoryCount} 个类目 · ${marketCount} 个目标市场`" />
      <StatTile label="已出评分" :value="scoredCount" tone="success"
        :sub="`覆盖率 ${profiles.length ? Math.round((scoredCount / profiles.length) * 100) : 0}%`" />
      <StatTile label="平均综合分" :value="avgScore" tone="default" sub="0-100，缺失维度不计权重" />
      <StatTile label="周度事实" :value="totalFacts" :sub="`最近同步 ${lastFactDate}`" />
      <StatTile label="建议推进" :value="produceCount" tone="success"
        :sub="`可补充 ${holdCount} · 需复核 ${reviewCount} · 放弃 ${delistCount}`" />
    </div>

    <div class="cb-layout-split">
      <section class="cb-card cb-span">
        <div class="cb-card-head"><h3 class="cb-card-title">研究档案</h3>
          <div style="display: flex; gap: 6px; align-items: center">
            <span class="cb-muted" style="font-size: 11.5px">命中 {{ filteredProfiles.length }} / {{ profiles.length }}</span>
            <el-button size="small" @click="load">刷新</el-button>
          </div></div>
        <div class="list-filter">
          <el-input v-model="kw" size="small" clearable placeholder="名称 / 类目" style="width: 150px" />
          <el-select v-model="fCat" size="small" clearable placeholder="类目" style="width: 110px">
            <el-option v-for="c in categories" :key="c" :label="c" :value="c" />
          </el-select>
          <el-select v-model="fSource" size="small" clearable placeholder="数据来源" style="width: 110px">
            <el-option v-for="t in ['MOCK','INTERNAL','PAID_EXTERNAL','OPEN_PUBLIC','TEST']" :key="t" :label="t" :value="t" />
          </el-select>
          <el-select v-model="fRec" size="small" clearable placeholder="评分结论" style="width: 110px">
            <el-option v-for="r in ['PRODUCE','SUPPLEMENT','REVIEW','DELIST']" :key="r"
              :label="recLabel(r)" :value="r" />
          </el-select>
        </div>
        <div class="cb-card-body tight">
          <el-table :data="filteredProfiles" size="small" highlight-current-row @row-click="select">
            <el-table-column prop="id" label="#" width="50" />
            <el-table-column prop="name" label="名称" min-width="130" show-overflow-tooltip />
            <el-table-column prop="category" label="类目" width="78" />
            <el-table-column label="来源" width="72">
              <template #default="{ row }">
                <el-tag size="small" :type="row.data_source === 'MOCK' ? 'warning' : 'success'">{{ row.data_source }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="评分结论" width="86">
              <template #default="{ row }">
                <StatusTag v-if="results[row.id]" :status="results[row.id].recommendation || 'REVIEW'"
                  :label="recLabel(results[row.id].recommendation || 'REVIEW')" />
                <span v-else class="cb-muted">未评分</span>
              </template>
            </el-table-column>
            <el-table-column label="综合分" width="66">
              <template #default="{ row }">
                <b v-if="results[row.id]">{{ results[row.id].total_score }}</b>
                <span v-else class="cb-muted">—</span>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="98">
              <template #default="{ row }">
                <StatusTag :status="row.status" :label="profileStatusLabel(row.status)" /></template>
            </el-table-column>
          </el-table>
        </div>
      </section>

      <section v-if="detail" class="detail">
        <div class="cb-card">
          <div class="cb-card-head">
            <h3 class="cb-card-title">{{ detail.profile.name }}</h3>
            <div style="display: flex; gap: 6px">
              <el-tag size="small" :type="detail.profile.data_source === 'MOCK' ? 'warning' : 'success'">{{ detail.profile.data_source }}</el-tag>
              <StatusTag :status="detail.profile.status" :label="profileStatusLabel(detail.profile.status)" />
            </div>
          </div>
          <div class="cb-card-body">
            <div class="toolbar-row">
              <el-button v-permission="buttonPermissionCode('/product-selection', 'manage-research')" size="small" type="primary" :loading="analyzing" :disabled="!auth.has('agent:selection') || !auth.has('selection:manage')" @click="analyze">运行五维分析</el-button>
              <el-checkbox v-model="includeTestData">显式包含模拟/测试数据（仅开发验证）</el-checkbox>
              <el-button v-permission="buttonPermissionCode('/product-selection', 'manage-research')" size="small" @click="factVisible = true">录入周度事实</el-button>
              <el-button v-permission="buttonPermissionCode('/product-selection', 'manage-research')" size="small" @click="sourceVisible = true">记录数据来源</el-button>
              <div class="spacer" />
              <el-select v-model="reviewDecision" size="small" style="width: 130px">
                <el-option label="评审通过" value="APPROVE" /><el-option label="评审驳回" value="REJECT" />
                <el-option label="需要修改" value="REVISE" />
              </el-select>
              <el-button v-permission="buttonPermissionCode('/product-selection', 'review-research')" size="small" :disabled="!auth.has('selection:review')" @click="review">提交评审</el-button>
            </div>

            <el-descriptions :column="3" size="small" border style="margin-bottom: 12px">
              <el-descriptions-item label="目标平台">{{ detail.profile.target_platform || '—' }}</el-descriptions-item>
              <el-descriptions-item label="目标市场">{{ detail.profile.target_market || '—' }}</el-descriptions-item>
              <el-descriptions-item label="周度事实">{{ detail.weekly_facts.length }} 条</el-descriptions-item>
            </el-descriptions>

            <el-alert title="选品 Agent：本档案按市场需求、竞争格局、供应商、动态成本、商品风险五维汇总已有证据。测试数据默认排除；本流程只读已存来源，不发起实时采集。结论和风险线索均需人工复核，最终立项/采购/上架决定由运营记录。" type="info" :closable="false" style="margin-bottom: 12px" />
            <div v-if="agentRun" class="cb-hint">LangGraph 运行 #{{ agentRun.run_id }} · 技能：{{ agentRun.skills_used.join(' → ') }} · 节点：{{ agentRun.nodes_executed.join(' → ') }} · <router-link :to="'/system/agent-runs'">查看运行记录</router-link></div>
            <div v-if="analysis" class="analysis">
              <div v-if="analysis.has_data === false" class="cb-hint danger">{{ analysis.message }}</div>
              <template v-else>
                <div class="score-row">
                  <div class="score-big">
                    <div class="score-num">{{ analysis.score?.total_score }}</div>
                    <div class="cb-muted">综合评分（0-100）</div>
                  </div>
                  <div class="score-parts">
                    <div v-for="(v, k) in analysis.score?.breakdown" :key="k" class="score-part">
                      <div class="sp-label">{{ partLabel(String(k)) }}</div>
                      <el-progress :percentage="Number(v.score ?? 0)" :stroke-width="8"
                                   :color="v.score === null ? '#d0d4dc' : '#3b5bdb'" />
                      <div class="sp-note">{{ v.score === null ? (v.note || '缺少数据') : `权重 ${(v.weight * 100).toFixed(0)}%` }}</div>
                    </div>
                  </div>
                  <div class="score-rec">
                    <StatusTag :status="analysis.recommendation" :label="recLabel(analysis.recommendation)" />
                    <div class="cb-muted" style="margin-top: 6px">覆盖率 {{ ((analysis.score?.coverage ?? 0) * 100).toFixed(0) }}%</div>
                  </div>
                </div>
                <el-alert v-for="(w, i) in (analysis.warnings || [])" :key="i" :title="w" type="warning" :closable="false"
                          style="margin-top: 8px" show-icon />
                <div class="money-grid">
                  <div class="money-item">
                    <div class="cb-muted">净销量</div><div class="money-val">{{ analysis.net_sales_qty }}</div>
                  </div>
                  <div class="money-item">
                    <div class="cb-muted">净收入</div><div class="money-val">{{ analysis.net_revenue }} {{ analysis.profit?.currency }}</div>
                  </div>
                  <div class="money-item">
                    <div class="cb-muted">毛利</div>
                    <div class="money-val">{{ analysis.profit?.gross_profit ?? '未知' }}</div>
                  </div>
                  <div class="money-item">
                    <div class="cb-muted">经营利润</div>
                    <div class="money-val">{{ analysis.profit?.operating_profit ?? '未知' }}</div>
                  </div>
                </div>
                <div class="cb-hint info" style="margin-top: 10px">
                  传统综合分仍是辅助排序分（市场趋势/竞争/利润）；项目评估另按五维证据和人工闸门审查。缺项保持未知，不以零补齐。
                </div>
              </template>
              <section v-if="analysis.opportunity_assessment" class="opportunity-assessment">
                <div class="opportunity-head">
                  <div>
                    <h4>立项 / 选品五维证据</h4>
                    <div class="cb-muted">覆盖 {{ analysis.opportunity_assessment.coverage?.complete_dimension_count ?? 0 }}/5 ·
                      {{ analysis.opportunity_assessment.coverage?.percent ?? 0 }}% ·
                      闸门：{{ decisionGateLabel(analysis.opportunity_assessment.decision_gate?.status) }}</div>
                  </div>
                  <el-tag type="warning" effect="plain">最终决策：未作出</el-tag>
                </div>
                <el-alert v-if="analysis.opportunity_assessment.data_quality?.warning" type="warning" show-icon :closable="false"
                  :title="analysis.opportunity_assessment.data_quality.warning" style="margin: 8px 0" />
                <div class="opportunity-grid">
                  <article v-for="dim in opportunityDimensions" :key="dim.key" class="opportunity-dimension">
                    <div class="opportunity-dimension-head">
                      <b>{{ dim.label }}</b>
                      <el-tag size="small" effect="plain" :type="dimensionTagType(dim.value?.status)">
                        {{ dimensionStatusLabel(dim.value?.status) }}
                      </el-tag>
                    </div>
                    <div class="dimension-summary">{{ dim.value?.summary || '暂无可用证据' }}</div>
                    <ul v-if="dim.value?.missing_fields?.length" class="dimension-missing">
                      <li v-for="field in dim.value.missing_fields" :key="field">待补：{{ field }}</li>
                    </ul>
                    <div v-for="line in dimensionEvidenceLines(dim)" :key="line" class="dimension-evidence">{{ line }}</div>
                    <div v-if="dim.key === 'product_risk' && riskEvidenceEntries(dim).length" class="dimension-risk-records">
                      <div v-for="entry in riskEvidenceEntries(dim)" :key="entry.id" class="risk-record">
                        <b>{{ entry.label }} · {{ entry.check.conclusion || '结论未知' }}</b>
                        <span>来源 {{ entry.check.source_name || entry.check.source || `#${entry.check.source_id ?? '未知'}` }} ·
                          时间 {{ entry.check.searched_at || '未知' }} · 查询词 {{ entry.check.query_terms?.join?.('、') || '未知' }}</span>
                        <span>相似度 {{ entry.check.similarity_level || '未知' }}<template v-if="entry.check.note"> · {{ entry.check.note }}</template></span>
                        <a v-if="externalHref(entry.check.evidence_url || entry.check.source_reference)"
                          :href="externalHref(entry.check.evidence_url || entry.check.source_reference) || undefined"
                          target="_blank" rel="noopener noreferrer">查看原始证据</a>
                        <span v-else class="cb-muted">证据链接未知</span>
                      </div>
                    </div>
                    <el-table v-if="dim.key === 'supplier' && dim.value?.evidence?.['1688_results']?.length"
                      :data="dim.value.evidence['1688_results']" size="small" max-height="190" style="margin-top: 8px">
                      <el-table-column prop="supplier_name" label="供应商" min-width="100" />
                      <el-table-column label="报价" width="90">
                        <template #default="{ row }">{{ row.unit_price ?? '未知' }} {{ row.currency || '' }}</template>
                      </el-table-column>
                      <el-table-column label="规格 / 件数" min-width="120">
                        <template #default="{ row }">{{ row.spec || '规格未知' }} · {{ row.set_pieces ?? '件数未知' }}</template>
                      </el-table-column>
                      <el-table-column prop="price_condition" label="成交条件" min-width="110" />
                      <el-table-column label="MOQ / 交期" width="110">
                        <template #default="{ row }">{{ row.moq ?? '未知' }} / {{ row.lead_time_days ?? '未知' }} 天</template>
                      </el-table-column>
                      <el-table-column label="来源" min-width="190" show-overflow-tooltip>
                        <template #default="{ row }">
                          <div>{{ row.source_name || `来源 #${row.source_id ?? '未知'}` }}</div>
                          <a v-if="externalHref(row.reference || row.source_reference)"
                            :href="externalHref(row.reference || row.source_reference) || undefined"
                            target="_blank" rel="noopener noreferrer">打开原始报价</a>
                          <span v-else class="cb-muted">{{ row.reference || row.source_reference || '引用未知/非网页' }}</span>
                        </template>
                      </el-table-column>
                    </el-table>
                    <div v-if="dim.value?.sources?.length" class="dimension-sources">
                      <div v-for="source in dim.value.sources" :key="source.source_id">
                        {{ source.source_name }} · {{ source.source_type }} · {{ source.fetched_at || '时间未知' }}
                        <span v-if="source.reference"> ·
                          <a v-if="externalHref(source.reference)" :href="externalHref(source.reference) || undefined"
                            target="_blank" rel="noopener noreferrer">打开来源记录</a>
                          <span v-else>{{ source.reference }}</span>
                        </span>
                      </div>
                    </div>
                  </article>
                </div>
                <div class="cb-hint info" style="margin-top: 8px">
                  {{ analysis.opportunity_assessment.decision_gate?.note }} · Agent 仅辅助判断；最终决定由运营人员人工记录。
                </div>
              </section>
            </div>
            <EmptyState v-else-if="results[detail.profile.id]" title="档案已有已保存评分"
              :description="`最近综合分 ${results[detail.profile.id].total_score ?? '—'} · 点击上方「运行五维分析」刷新五维证据闸门与当前待补项。`" />
            <EmptyState v-else title="尚未运行五维分析" description="基于本档案已存周度事实和结构化来源，分析需求、竞争、供应、成本与风险" />

            <div style="margin-top: 14px; display: flex; gap: 8px; align-items: center">
              <el-select v-model="finalDecision" size="small" style="width: 150px">
                <el-option label="PRODUCE 开发上架" value="PRODUCE" />
                <el-option label="SUPPLEMENT 补充选品" value="SUPPLEMENT" />
                <el-option label="DELIST 放弃" value="DELIST" />
              </el-select>
              <el-button v-permission="buttonPermissionCode('/product-selection', 'manage-research')" size="small" type="primary" plain @click="decide">提交测款决策</el-button>
              <span class="cb-muted" style="font-size: 11.5px">PRODUCE 需要已有评审记录</span>
            </div>
          </div>
        </div>

        <div class="cb-card" style="margin-top: 12px">
          <div class="cb-card-head">
            <h3 class="cb-card-title">周度事实与趋势</h3>
            <span class="cb-muted">{{ detail.weekly_facts.length }} 周 · 事实可追溯到来源表</span>
          </div>
          <div class="cb-card-body">
            <div v-if="!detail.weekly_facts.length">
              <EmptyState title="还没有周度事实" description="点「录入周度事实」补一周的净销量/净收入/竞争度，评分才有依据。" />
            </div>
            <template v-else>
              <div class="fact-kpis">
                <div class="fk"><span>最新周净销量</span><b>{{ factStat.latestQty ?? '—' }}</b></div>
                <div class="fk"><span>环比</span>
                  <b :class="(factStat.wow ?? 0) >= 0 ? 'up' : 'down'">
                    {{ factStat.wow == null ? '—' : (factStat.wow > 0 ? '+' : '') + (factStat.wow * 100).toFixed(1) + '%' }}</b></div>
                <div class="fk"><span>最新周净收入</span><b>{{ factStat.latestRevenue ?? '—' }} {{ detail.weekly_facts[0]?.currency }}</b></div>
                <div class="fk"><span>累计毛利率</span><b>{{ factStat.margin == null ? '未知' : (factStat.margin * 100).toFixed(1) + '%' }}</b></div>
                <div class="fk"><span>平均趋势分</span><b>{{ factStat.avgTrend ?? '—' }}</b></div>
              </div>
              <div class="spark">
                <span v-for="f in factsAsc" :key="f.id" class="spark-col"
                  :title="`${String(f.week_start).slice(0, 10)} 净销量 ${f.net_sales_qty}`">
                  <i :style="{ height: barH(f) + 'px' }" />{{ String(f.week_start).slice(5, 10) }}
                </span>
              </div>
              <el-table :data="factsAsc" size="small" max-height="240">
                <el-table-column label="周起始" width="110">
                  <template #default="{ row }">{{ String(row.week_start).slice(0, 10) }}</template>
                </el-table-column>
                <el-table-column prop="net_sales_qty" label="净销量" width="90" />
                <el-table-column label="净收入" width="120">
                  <template #default="{ row }">{{ row.net_revenue }} {{ row.currency }}</template>
                </el-table-column>
                <el-table-column label="毛利" width="110">
                  <template #default="{ row }">{{ row.gross_profit ?? '未知' }}</template>
                </el-table-column>
                <el-table-column prop="competition_index" label="竞争度" width="85" />
                <el-table-column prop="trend_score" label="趋势分" width="85" />
                <el-table-column prop="data_source" label="来源" width="100" />
              </el-table>
            </template>
          </div>
        </div>

        <div class="cb-card" style="margin-top: 12px">
          <div class="cb-card-head"><h3 class="cb-card-title">数据来源（可追溯）</h3>
            <span class="cb-muted">{{ detail.sources.length }} 条</span></div>
          <div class="cb-card-body tight">
            <el-table :data="detail.sources" size="small">
              <el-table-column prop="source_name" label="来源" min-width="140" />
              <el-table-column prop="source_type" label="类型" width="120" />
              <el-table-column label="引用" min-width="130" show-overflow-tooltip>
                <template #default="{ row }">
                  <a v-if="externalHref(row.reference)" :href="externalHref(row.reference) || undefined"
                    target="_blank" rel="noopener noreferrer">{{ row.reference }}</a>
                  <span v-else>{{ row.reference || '—' }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="confidence" label="置信度" width="80" />
            </el-table>
          </div>
        </div>
      </section>
      <section v-else class="cb-card"><EmptyState title="请选择研究档案" description="左侧列表中选择一条档案查看详情" /></section>
    </div>

    <el-dialog v-model="createVisible" title="新建商品研究档案" width="500px">
      <el-form label-position="top">
        <el-form-item label="名称"><el-input v-model="newProfile.name" /></el-form-item>
        <el-form-item label="类目"><el-input v-model="newProfile.category" /></el-form-item>
        <el-form-item label="目标平台"><el-input v-model="newProfile.target_platform" placeholder="Amazon / Shopee / TikTok" /></el-form-item>
        <el-form-item label="目标市场"><el-input v-model="newProfile.target_market" placeholder="US / SG / JP" /></el-form-item>
        <el-form-item label="数据来源">
          <el-select v-model="newProfile.data_source" style="width: 100%">
            <el-option v-for="t in ['MOCK', 'INTERNAL', 'PAID_EXTERNAL', 'OPEN_PUBLIC']" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/product-selection', 'manage-research')" type="primary" @click="createProfile">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="factVisible" title="录入周度事实" width="500px">
      <el-form label-position="top">
        <el-alert type="info" :closable="false" style="margin-bottom: 12px"
          title="净销量、净收入和币种为必填观测；只有确认该周为零时才填 0，退款/退货后的净额可为负数。竞争度、趋势分和毛利可留空，留空保持未知。MOCK/TEST 来源默认排除；真实数据请选 INTERNAL、PAID_EXTERNAL 或 OPEN_PUBLIC。" />
        <el-form-item label="周起始日"><el-date-picker v-model="fact.week_start" type="date" value-format="YYYY-MM-DD" style="width:100%" /></el-form-item>
        <div style="display:grid; grid-template-columns:1fr 1fr; gap: 0 12px">
          <el-form-item label="净销量（必填）"><el-input-number v-model="fact.net_sales_qty" :step="1" placeholder="无销量时明确填 0" style="width:100%" /></el-form-item>
          <el-form-item label="净收入（必填）"><el-input-number v-model="fact.net_revenue" :precision="2" placeholder="无收入时明确填 0" style="width:100%" /></el-form-item>
          <el-form-item label="毛利（可选）"><el-input-number v-model="fact.gross_profit" placeholder="未知时留空" style="width:100%" /></el-form-item>
          <el-form-item label="竞争度 (0-1，可选)"><el-input-number v-model="fact.competition_index" :min="0" :max="1" :step="0.1" placeholder="未知时留空" style="width:100%" /></el-form-item>
          <el-form-item label="趋势评分 (0-100，可选)"><el-input-number v-model="fact.trend_score" :min="0" :max="100" placeholder="未知时留空" style="width:100%" /></el-form-item>
          <el-form-item label="币种（必填）"><el-input v-model="fact.currency" placeholder="例如 USD、CNY、SGD" /></el-form-item>
          <el-form-item label="数据来源">
            <el-select v-model="fact.data_source" style="width:100%">
              <el-option v-for="t in ['MOCK', 'INTERNAL', 'PAID_EXTERNAL', 'OPEN_PUBLIC']" :key="t" :label="t" :value="t" />
            </el-select>
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="factVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/product-selection', 'manage-research')" type="primary" @click="saveFact">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="sourceVisible" title="记录数据来源" width="500px">
      <el-form label-position="top">
        <el-alert type="info" :closable="false" style="margin-bottom: 12px"
          title="MOCK/TEST 来源及证据行默认排除。动态成本请显式填写成本/汇率时点和有效期；未知字段留空，不以 0 代替。" />
        <el-form-item label="来源名称"><el-input v-model="sourceForm.source_name" /></el-form-item>
        <el-form-item label="来源类型">
          <el-select v-model="sourceForm.source_type" style="width: 100%">
            <el-option v-for="t in ['MOCK', 'INTERNAL', 'PAID_EXTERNAL', 'OPEN_PUBLIC']" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
        <el-form-item label="引用/链接"><el-input v-model="sourceForm.reference" /></el-form-item>
        <el-form-item label="证据维度">
          <el-select v-model="sourceForm.dimension" clearable style="width: 100%" placeholder="选择来源主要支撑的维度">
            <el-option label="市场需求（另有周度事实）" value="market_demand" />
            <el-option label="竞争格局" value="competition" />
            <el-option label="供应商 / 1688 结果" value="supplier" />
            <el-option label="动态成本模型" value="dynamic_cost" />
            <el-option label="商品风险检查" value="product_risk" />
          </el-select>
        </el-form-item>
        <el-form-item label="结构化证据（JSON，可选）">
          <el-input v-model="sourceForm.evidence_json" type="textarea" :rows="6"
            placeholder='按维度填写 JSON：market_demand 用 demand_observations；competition 用 competitors/competition_index_observations；supplier 用 supplier_quotes；dynamic_cost 用 cost_model、cost_as_of、fx_as_of 与 validity_days；product_risk 用 risk_checks。未知字段留空，完整格式见后端 docs。' />
        </el-form-item>
        <el-form-item label="旧字段兼容：单位成本（须补完整动态成本模型）">
          <el-input-number v-model="sourceForm.unit_cost" :min="0" :precision="2" />
          <span class="cb-muted" style="margin-left: 8px">单独录入不足以计算利润率</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="sourceVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/product-selection', 'manage-research')" type="primary" @click="saveSource">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="profitVisible" title="利润测算器（确定性计算）" width="560px">
      <el-form label-position="top">
        <div style="display:grid; grid-template-columns:1fr 1fr; gap: 0 12px">
          <el-form-item label="净收入"><el-input-number v-model="profitForm.net_revenue" :min="0" style="width:100%" /></el-form-item>
          <el-form-item label="销量"><el-input-number v-model="profitForm.units_sold" :min="0" style="width:100%" /></el-form-item>
          <el-form-item label="单位成本（留空表示未知）"><el-input-number v-model="profitForm.unit_cost" :min="0" style="width:100%" /></el-form-item>
          <el-form-item label="平台佣金率"><el-input-number v-model="profitForm.platform_fee_rate" :min="0" :max="1" :step="0.01" style="width:100%" /></el-form-item>
          <el-form-item label="物流成本"><el-input-number v-model="profitForm.logistics_cost" :min="0" style="width:100%" /></el-form-item>
        </div>
      </el-form>
      <div v-if="profitResult">
        <dl class="cb-kv">
          <dt>成本已知</dt><dd>{{ profitResult.cost_known ? '是' : '否' }}</dd>
          <dt>毛利</dt><dd>{{ profitResult.gross_profit ?? '无法计算' }}</dd>
          <dt>经营利润</dt><dd>{{ profitResult.operating_profit ?? '无法计算' }}</dd>
          <dt>毛利率</dt><dd>{{ profitResult.gross_margin ?? '—' }}</dd>
        </dl>
        <div v-if="profitResult.warning" class="cb-hint" style="margin-top: 8px">{{ profitResult.warning }}</div>
      </div>
      <template #footer>
        <el-button @click="profitVisible = false">关闭</el-button>
        <el-button v-permission="buttonPermissionCode('/product-selection', 'manage-research')" type="primary" @click="calcProfit">计算</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import StatusTag from '@/components/StatusTag.vue'
import EmptyState from '@/components/EmptyState.vue'
import StatTile from '@/components/StatTile.vue'
import { selectionApi, systemApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { buttonPermissionCode } from '@/router/menu'

const auth = useAuthStore()
const route = useRoute()
const profiles = ref<any[]>([])
const results = ref<Record<number, any>>({})
const kw = ref('')
const fCat = ref('')
const fSource = ref('')
const fRec = ref('')
const detail = ref<any>(null)
const analysis = ref<any>(null)
const includeTestData = ref(false)
const analyzing = ref(false)
const agentRun = ref<any>(null)
const createVisible = ref(false)
const factVisible = ref(false)
const sourceVisible = ref(false)
const profitVisible = ref(false)
const reviewDecision = ref('APPROVE')
const finalDecision = ref('PRODUCE')
const profitResult = ref<any>(null)

const newProfile = reactive({ name: '', category: '', target_platform: 'Amazon', target_market: 'US', data_source: 'MOCK' })
const fact = reactive({
  week_start: '', net_sales_qty: undefined as number | undefined,
  net_revenue: undefined as number | undefined, gross_profit: undefined as number | undefined,
  competition_index: undefined as number | undefined, trend_score: undefined as number | undefined,
  currency: '', data_source: 'MOCK',
})
const sourceForm = reactive({
  source_name: '', source_type: 'MOCK', reference: '', unit_cost: undefined as number | undefined,
  dimension: '', evidence_json: '',
})
const profitForm = reactive({ net_revenue: 0, units_sold: 0, unit_cost: undefined as number | undefined, platform_fee_rate: 0.15, logistics_cost: 0, currency: 'CNY' })

const uniq = (arr: any[]) => Array.from(new Set(arr.filter(Boolean)))
const categories = computed(() => uniq(profiles.value.map((p) => p.category)))
const categoryCount = computed(() => categories.value.length)
const marketCount = computed(() => uniq(profiles.value.map((p) => p.target_market)).length)
const scoredCount = computed(() => Object.keys(results.value).length)
const avgScore = computed(() => {
  const xs = Object.values(results.value).map((r: any) => r.total_score).filter((v: any) => v != null) as number[]
  if (!xs.length) return '—'
  return (xs.reduce((a, b) => a + b, 0) / xs.length).toFixed(1)
})
const totalFacts = computed(() => profiles.value.reduce((n, p) => n + (p.weekly_fact_count || 0), 0))
const lastFactDate = computed(() => {
  const ds = profiles.value.map((p) => p.last_fact_week).filter(Boolean).sort()
  return ds.length ? String(ds[ds.length - 1]).slice(0, 10) : '—'
})
const recCount = (r: string) => Object.values(results.value).filter((x: any) => (x.recommendation || 'REVIEW') === r).length
const produceCount = computed(() => recCount('PRODUCE'))
const holdCount = computed(() => recCount('SUPPLEMENT'))
const reviewCount = computed(() => recCount('REVIEW'))
const delistCount = computed(() => recCount('DELIST'))

const filteredProfiles = computed(() => profiles.value.filter((p) => {
  if (kw.value) {
    const k = kw.value.toLowerCase()
    if (!`${p.name} ${p.category}`.toLowerCase().includes(k)) return false
  }
  if (fCat.value && p.category !== fCat.value) return false
  if (fSource.value && p.data_source !== fSource.value) return false
  if (fRec.value) {
    const rec = results.value[p.id]?.recommendation || 'REVIEW'
    if (rec !== fRec.value) return false
  }
  return true
}))

const factsAsc = computed(() => [...(detail.value?.weekly_facts || [])]
  .sort((a: any, b: any) => String(a.week_start).localeCompare(String(b.week_start))))
const factStat = computed(() => {
  const fs = factsAsc.value
  if (!fs.length) return { latestQty: null, latestRevenue: null, wow: null, margin: null, avgTrend: null }
  const cur = fs[fs.length - 1]
  const prev = fs.length > 1 ? fs[fs.length - 2] : null
  const qty = fs.reduce((n: number, f: any) => n + (f.net_sales_qty ?? 0), 0)
  const rev = fs.reduce((n: number, f: any) => n + (f.net_revenue ?? 0), 0)
  const grossProfitKnown = fs.every((f: any) => f.gross_profit != null)
  const gp = grossProfitKnown ? fs.reduce((n: number, f: any) => n + f.gross_profit, 0) : null
  const trends = fs.map((f: any) => f.trend_score).filter((v: any) => v != null) as number[]
  return {
    latestQty: cur.net_sales_qty,
    latestRevenue: cur.net_revenue,
    wow: prev && prev.net_sales_qty ? (cur.net_sales_qty - prev.net_sales_qty) / prev.net_sales_qty : null,
    margin: gp != null && rev ? gp / rev : null,
    avgTrend: trends.length ? (trends.reduce((a, b) => a + b, 0) / trends.length).toFixed(1) : null,
  }
})
const barH = (f: any) => {
  const all = factsAsc.value.map((x: any) => x.net_sales_qty || 0)
  const max = Math.max(...all, 1)
  return Math.max(4, Math.round(((f.net_sales_qty || 0) / max) * 44))
}

const profileStatusLabel = (s: string) => ({
  DRAFT: '草稿', SCREENED: '已评分', REVIEWED: '已评审', APPROVED: '已通过',
  REJECTED: '已驳回', ARCHIVED: '已归档',
} as any)[s] || s

const partLabel = (k: string) => ({ market_trend: '市场趋势', competition: '竞争度', profit: '利润' } as any)[k] || k
const opportunityDimensions = computed(() => {
  const dims = analysis.value?.opportunity_assessment?.dimensions || {}
  return [
    ['market_demand', '市场需求'], ['competition', '竞争格局'], ['supplier', '供应商'],
    ['dynamic_cost', '动态成本'], ['product_risk', '商品风险'],
  ].map(([key, label]) => ({ key, label, value: dims[key] || {} }))
})
const dimensionStatusLabel = (s?: string) => ({
  OBSERVED: '已观察', NO_EVIDENCE: '无证据',
  SOURCE_RECORDED_UNSTRUCTURED: '仅有来源，缺结构化指标',
  SOURCE_RECORDED_NO_STRUCTURED_COST_MODEL: '有来源，缺成本模型',
  SOURCE_RECORDED_NO_STRUCTURED_QUOTES: '有来源，缺报价',
  AMBIGUOUS_COST_SOURCE_ORDER: '多份成本来源时间不明',
  NOT_PROVIDED: '未提供', INCOMPLETE: '成本缺项', COMPLETE: '时效有效',
  COMPLETE_FRESHNESS_UNKNOWN: '时效未确认', WITHIN_VALIDITY: '有效期内',
  AS_OF_UNKNOWN: '时点未知', VALIDITY_UNKNOWN: '有效期未知', UNKNOWN_OR_UNBOUNDED: '有效期未确认',
  STALE: '已过期', FUTURE_DATED: '日期异常', SOURCE_DATE_ONLY: '仅有观测日期', UNKNOWN: '未知',
  QUOTES_RECORDED_NEED_VERIFICATION: '报价待核验', VERIFIED_1688_SAMPLE_READY: '至少 3 条已核验',
  THREE_OR_MORE_1688_RESULTS_NEED_VERIFICATION: '至少 3 条，待核验',
  INSUFFICIENT_1688_RESULTS: '1688 样本不足', NON_1688_QUOTES_RECORDED: '非 1688 报价',
  NOT_CHECKED: '未检查', RISK_FLAG: '有风险线索',
  RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW: '记录未见线索，待人工复核',
  INCOMPLETE_OR_UNKNOWN: '不完整/未知',
} as any)[s || ''] || s || '未知'
const dimensionTagType = (s?: string) => {
  if (s === 'RISK_FLAG' || s === 'STALE' || s === 'FUTURE_DATED') return 'danger'
  if (s === 'OBSERVED' || s === 'COMPLETE' || s === 'VERIFIED_1688_SAMPLE_READY' ||
      s === 'RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW') return 'success'
  if (s === 'INCOMPLETE' || s === 'INCOMPLETE_OR_UNKNOWN' || s === 'INSUFFICIENT_1688_RESULTS' ||
      s === 'COMPLETE_FRESHNESS_UNKNOWN' || s === 'THREE_OR_MORE_1688_RESULTS_NEED_VERIFICATION' ||
      s === 'AMBIGUOUS_COST_SOURCE_ORDER') return 'warning'
  return 'info'
}
const decisionGateLabel = (s?: string) => ({
  READY_FOR_HUMAN_REVIEW: '待人工复核', EVIDENCE_GAPS: '证据待补',
  HUMAN_RISK_REVIEW_REQUIRED: '风险人工复核', TEST_DATA_INCLUDED_HUMAN_REVIEW_ONLY: '包含测试数据，仅开发验证',
} as any)[s || ''] || s || '未运行'
const externalHref = (value: unknown): string | null => {
  const raw = String(value || '').trim()
  if (!raw) return null
  try {
    const parsed = new URL(raw)
    return ['http:', 'https:'].includes(parsed.protocol) ? parsed.href : null
  } catch {
    return null
  }
}
const riskEvidenceEntries = (dim: any) => {
  const groups = dim.value?.evidence?.required_checks || {}
  return Object.entries(groups).flatMap(([key, value]: [string, any]) =>
    (value.checks || []).map((check: any, index: number) => ({
      id: `${key}-${check.source_id ?? 'source'}-${index}`,
      key,
      label: value.label || key,
      check,
    })),
  )
}
const dimensionEvidenceLines = (dim: any): string[] => {
  const e = dim.value?.evidence || {}
  if (dim.key === 'market_demand') {
    const range = e.date_range || {}
    const observations = e.source_observations || []
    return [
      `周度事实 ${e.weekly_fact_count ?? 0} 条 · 结构化需求指标 ${observations.length} 条 · ${range.from || '起始未知'} 至 ${range.to || '结束未知'} · 最新记录 ${e.latest_fact_age_days == null ? '时效未知' : `${e.latest_fact_age_days} 天前`}`,
      `记录销量合计 ${e.recorded_units_total ?? '未知'} · 收入按币种分列`,
      ...observations.slice(0, 5).map((row: any) =>
        `需求观测：${row.metric || '指标未知'} ${row.value ?? '未知'} ${row.unit || ''} · ${row.period || '期间未知'} · ${row.geography || '地域未知'} · ${row.source_name || `来源 #${row.source_id ?? '未知'}`}`),
      ...(observations.length > 5 ? [`另有 ${observations.length - 5} 条需求观测，详见来源记录`] : []),
    ]
  }
  if (dim.key === 'competition') {
    const sourceIndices = e.source_index_observations || []
    const competitors = e.sample_competitors || []
    return [
      `竞争指标 ${e.competition_index_count ?? 0} 条 · 结构化竞品样本 ${e.competitor_sample_count ?? 0} 条 · 指标口径与样本范围以来源为准`,
      ...(e.competition_index_latest_weekly_fact == null ? [] : [`最近周度竞争指标 ${e.competition_index_latest_weekly_fact}`]),
      ...sourceIndices.slice(0, 3).map((row: any) =>
        `来源指标：${row.value ?? '未知'} ${row.unit || ''} · ${row.definition || '定义未知'} · ${row.observed_at || '观测时间未知'} · ${row.source_name || `来源 #${row.source_id ?? '未知'}`}`),
      ...competitors.slice(0, 4).map((row: any) =>
        `竞品样本：${row.title || row.asin || '商品标识未知'} · 价格 ${row.price ?? '未知'} ${row.currency || ''} · 排名 ${row.rank ?? '未知'} · ${row.source_name || `来源 #${row.source_id ?? '未知'}`}`),
      ...(sourceIndices.length > 3 ? [`另有 ${sourceIndices.length - 3} 条来源竞争指标`] : []),
      ...(competitors.length > 4 ? [`另有 ${competitors.length - 4} 条竞品样本`] : []),
    ]
  }
  if (dim.key === 'supplier') return [
    `1688 结果 ${e['1688_result_count'] ?? 0} 条 · 已核验 ${e.verified_1688_result_count ?? 0} 条 · 报价可进入利润模型：否`,
  ]
  if (dim.key === 'dynamic_cost') {
    const margin = e.calculation?.margin
    const marginLabel = e.current_decision_usable ? '当前可供人工复核模型净利率' : '存档模型测算净利率（非当前结论）'
    return [
      `${marginLabel} ${margin == null ? '未知' : `${(margin * 100).toFixed(1)}%`} · 成本时效 ${dimensionStatusLabel(e.cost_freshness)} · 汇率时效 ${dimensionStatusLabel(e.fx_freshness)}`,
      `成本时间 ${e.cost_as_of || '未知'} · 汇率时间 ${e.fx_as_of || '未知'} · 数据入档 ${e.source_recorded_at || '未知'}`,
    ]
  }
  if (dim.key === 'product_risk') {
    const groups = e.required_checks || {}
    return Object.entries(groups).map(([key, value]: [string, any]) =>
      `${value.label || key}：${dimensionStatusLabel(value.status)}（${value.checks?.length || 0} 条记录）`)
  }
  return []
}
const recLabel = (r: string) => ({
  PROCEED: '建议推进', HOLD: '暂缓观察', REVIEW: '需复核', REJECT: '建议放弃',
  PRODUCE: '建议开发', SUPPLEMENT: '可补充', DELIST: '建议放弃',
} as any)[r] || r

async function load() {
  profiles.value = await selectionApi.profiles()
  const rs = await selectionApi.results()
  const map: Record<number, any> = {}
  ;(rs || []).slice().sort((a: any, b: any) => (a.id || 0) - (b.id || 0))
    .forEach((r: any) => { map[r.profile_id] = r })
  results.value = map
  const rawId = Array.isArray(route.query.profile_id) ? route.query.profile_id[0] : route.query.profile_id
  const targetId = Number(rawId)
  if (targetId) {
    const target = profiles.value.find((profile) => Number(profile.id) === targetId)
    if (target) await select(target)
  }
}

watch(() => route.query.profile_id, async (value) => {
  const rawId = Array.isArray(value) ? value[0] : value
  const targetId = Number(rawId)
  const target = profiles.value.find((profile) => Number(profile.id) === targetId)
  if (targetId && target) await select(target)
})

async function select(row: any) {
  detail.value = await selectionApi.detail(row.id)
  analysis.value = null
  agentRun.value = null
}

async function createProfile() {
  if (!newProfile.name) return ElMessage.warning('请填写名称')
  const p = await selectionApi.createProfile({ ...newProfile })
  createVisible.value = false
  await load()
  const row = profiles.value.find((x) => x.id === p.id)
  if (row) await select(row)
}

async function saveFact() {
  if (!detail.value) return
  if (!fact.week_start) return ElMessage.warning('请选择周起始日')
  const netQtyText = String(fact.net_sales_qty ?? '').trim()
  const netRevenueText = String(fact.net_revenue ?? '').trim()
  if (!netQtyText || !Number.isInteger(Number(netQtyText)))
    return ElMessage.warning('请填写有效的净销量；仅在确认无销量时填写 0')
  if (!netRevenueText || !Number.isFinite(Number(netRevenueText)))
    return ElMessage.warning('请填写有效的净收入；仅在确认无收入时填写 0')
  const currency = String(fact.currency || '').trim().toUpperCase()
  if (!/^[A-Z]{3}$/.test(currency)) return ElMessage.warning('请填写三位币种代码，例如 USD、CNY 或 SGD')
  const optionalNumber = (value: any) => {
    if (value == null || String(value).trim() === '') return undefined
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : null
  }
  const optionalInputs = [fact.gross_profit, fact.competition_index, fact.trend_score]
  if (optionalInputs.some((value) => value != null && String(value).trim() !== '' && !Number.isFinite(Number(value))))
    return ElMessage.warning('可选数值字段必须是有效数字；未知时请留空')
  await selectionApi.addFact(detail.value.profile.id, {
    ...fact, net_sales_qty: Number(netQtyText), net_revenue: Number(netRevenueText), currency,
    gross_profit: optionalNumber(fact.gross_profit),
    competition_index: optionalNumber(fact.competition_index),
    trend_score: optionalNumber(fact.trend_score),
  })
  factVisible.value = false
  fact.week_start = ''
  fact.net_sales_qty = undefined
  fact.net_revenue = undefined
  fact.gross_profit = undefined
  fact.competition_index = undefined
  fact.trend_score = undefined
  fact.currency = ''
  detail.value = await selectionApi.detail(detail.value.profile.id)
  ElMessage.success('已保存')
}

async function saveSource() {
  if (!detail.value) return
  if (!sourceForm.source_name) return ElMessage.warning('请填写来源名称')
  if (sourceForm.unit_cost != null && sourceForm.dimension && sourceForm.dimension !== 'dynamic_cost')
    return ElMessage.warning('单位成本字段仅用于动态成本来源；供应商报价请录入 supplier_quotes，不会自动计入利润')
  let evidence: Record<string, any> = {}
  if (sourceForm.evidence_json.trim()) {
    try {
      const parsed = JSON.parse(sourceForm.evidence_json)
      if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') throw new Error('结构化证据必须是 JSON 对象')
      evidence = parsed
    } catch (error: any) {
      return ElMessage.warning(error?.message || '结构化证据 JSON 格式错误')
    }
  }
  if (sourceForm.dimension) evidence.dimension = sourceForm.dimension
  if (sourceForm.unit_cost !== undefined && sourceForm.unit_cost !== null) evidence.unit_cost = sourceForm.unit_cost
  const payload: any = {
    source_name: sourceForm.source_name, source_type: sourceForm.source_type, reference: sourceForm.reference,
  }
  if (Object.keys(evidence).length) payload.payload = evidence
  await selectionApi.addSource(detail.value.profile.id, payload)
  sourceVisible.value = false
  sourceForm.source_name = ''
  sourceForm.reference = ''
  sourceForm.unit_cost = undefined
  sourceForm.dimension = ''
  sourceForm.evidence_json = ''
  detail.value = await selectionApi.detail(detail.value.profile.id)
  ElMessage.success('已记录数据来源')
}

async function analyze() {
  if (!detail.value) return
  analyzing.value = true
  try {
    const run: any = await systemApi.runAgent('product_selection', {
      action: 'analyze',
      params: { profile_id: detail.value.profile.id, include_test_data: includeTestData.value },
    })
    agentRun.value = run
    analysis.value = run.data
    await load()
    detail.value = await selectionApi.detail(detail.value.profile.id)
  } finally {
    analyzing.value = false
  }
}

async function review() {
  if (!detail.value) return
  await selectionApi.review(detail.value.profile.id, reviewDecision.value, '')
  ElMessage.success('评审已记录')
  detail.value = await selectionApi.detail(detail.value.profile.id)
}

async function decide() {
  if (!detail.value) return
  await selectionApi.decide(detail.value.profile.id, finalDecision.value, '')
  ElMessage.success('决策已记录')
  detail.value = await selectionApi.detail(detail.value.profile.id)
}

async function calcProfit() {
  const payload: any = { ...profitForm }
  if (payload.unit_cost === undefined) delete payload.unit_cost
  profitResult.value = await selectionApi.profitCalc(payload)
}

onMounted(load)
</script>

<style scoped>
.kpi-row { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
@media (max-width: 1280px) { .kpi-row { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
.list-filter { display: flex; gap: 6px; padding: 8px 12px 0; flex-wrap: wrap; }
.fact-kpis { display: flex; gap: 22px; flex-wrap: wrap; margin-bottom: 8px; }
.fact-kpis .fk span { display: block; font-size: 11px; color: var(--cb-text-muted); }
.fact-kpis .fk b { font-size: 15px; }
.fact-kpis .up { color: #1f9d55; }
.fact-kpis .down { color: #d64545; }
.spark { display: flex; align-items: flex-end; gap: 4px; height: 56px; margin-bottom: 6px; }
.spark-col { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: flex-end;
  font-size: 9px; color: var(--cb-text-muted); }
.spark-col i { display: block; width: 70%; background: #9db8ef; border-radius: 2px 2px 0 0; }
.cb-layout-split { display: grid; grid-template-columns: 545px minmax(0, 1fr); gap: 16px; align-items: start; }
.toolbar-row { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; flex-wrap: wrap; }
.toolbar-row .spacer { flex: 1; }
.score-row { display: flex; gap: 24px; align-items: center; flex-wrap: wrap; }
.score-big { text-align: center; min-width: 110px; }
.score-num { font-size: 40px; font-weight: 600; letter-spacing: -1px; color: var(--cb-primary); }
.score-parts { flex: 1; display: flex; gap: 18px; flex-wrap: wrap; min-width: 240px; }
.score-part { min-width: 130px; flex: 1; }
.sp-label { font-size: 11.5px; color: var(--cb-text-secondary); margin-bottom: 4px; }
.sp-note { font-size: 10.5px; color: var(--cb-text-muted); margin-top: 2px; }
.money-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-top: 12px; }
.money-item { border: 1px solid var(--cb-border); border-radius: 6px; padding: 8px 10px; background: #fafbfc; }
.money-val { font-size: 15px; font-weight: 600; margin-top: 3px; }
.opportunity-assessment { margin-top: 16px; padding-top: 12px; border-top: 1px solid var(--cb-border); }
.opportunity-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 8px; }
.opportunity-head h4 { margin: 0 0 4px; font-size: 14px; }
.opportunity-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 8px; }
.opportunity-dimension { min-width: 0; padding: 10px; border: 1px solid var(--cb-border); border-radius: 7px; background: #fff; }
.opportunity-dimension-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 7px; }
.dimension-summary { color: var(--cb-text-secondary); font-size: 12px; line-height: 1.55; }
.dimension-missing { padding-left: 17px; margin: 7px 0 0; color: #9a5a12; font-size: 11px; }
.dimension-evidence, .dimension-sources { margin-top: 6px; color: var(--cb-text-muted); font-size: 10.5px; line-height: 1.45; overflow-wrap: anywhere; }
.dimension-sources { padding-top: 5px; border-top: 1px dashed var(--cb-border); }
.dimension-risk-records { display: grid; gap: 7px; margin-top: 8px; }
.risk-record { display: grid; gap: 3px; padding: 7px; border: 1px solid var(--cb-border); border-radius: 5px; font-size: 10.5px; line-height: 1.45; overflow-wrap: anywhere; }
.risk-record b { color: var(--cb-text-primary); }
@media (max-width: 1200px) { .cb-layout-split { grid-template-columns: 1fr; } .money-grid { grid-template-columns: 1fr 1fr; } }
</style>
