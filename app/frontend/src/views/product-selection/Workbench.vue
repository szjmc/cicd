<template>
  <div class="cb-page wb">
    <PageHeader title="选品工作台"
      description="全类目已存商品筛查 · DataHub 1688 货源对比 · 人工复核与利润测算。缺失数据保持未知，测试记录不用于生产判断。">
      <template #actions>
        <el-tag v-if="overview?.contains_test_data" type="warning" effect="plain" size="small">
          含测试数据
        </el-tag>
        <el-select v-model="runId" size="small" style="width: 300px" @change="reload" placeholder="选择选品任务">
          <el-option v-for="r in runs" :key="r.id" :label="r.name" :value="r.id">
            <span>{{ r.name }}</span>
            <span class="opt-tail">{{ r.counts?.total || 0 }} 个商品 · {{ statusLabel(r.status) }}</span>
          </el-option>
        </el-select>
        <el-button size="small" @click="$router.push('/product-selection/competitors')">竞品分析</el-button>
        <el-button v-permission="buttonPermissionCode('/product-selection/workbench', 'use-selection-agent')" size="small" type="primary" plain :disabled="!canRunScreening"
          @click="screeningSetupVisible = true">Agent 候选分析</el-button>
        <el-button size="small" :loading="loading" @click="reload">刷新</el-button>
      </template>
    </PageHeader>

    <el-alert v-if="!loading && !run" type="info" :closable="false" show-icon style="margin-bottom: 14px"
      title="当前组织还没有选品任务。数据中心商品不会自动进入选品工作台；请通过选品任务接口创建任务并录入数据。" />

    <!-- ── KPI ───────────────────────────────────────────── -->
    <div class="kpi-row">
      <StatTile label="候选商品" :value="counts.CANDIDATE || 0" tone="success"
        :sub="`净利率达标且风险清晰 · 三区共 ${totalInRun} 个`" />
      <StatTile label="待确认" :value="counts.PENDING || 0" tone="warning"
        :sub="`${openQuestions} 条未决问题待补充`" />
      <StatTile label="已排除" :value="counts.EXCLUDED || 0"
        :sub="`规则/测算/人工三类原因`" />
      <StatTile label="本次扫描" :value="run?.total_scanned || 0"
        :sub="`末端定论 ${funnelDecided} 条 · ${criteriaLabel}`" />
      <StatTile label="平均净利率" :value="avgMargin" tone="default"
        :sub="`当前列表 ${items.length} 个 · 门槛 ${pct(overview?.margin_threshold || 0.3)}`" />
    </div>

    <!-- ── 分区导航：常用入口前置，商品列表成为页面主体 ───── -->
    <nav class="workspace-nav" aria-label="商品分区">
      <div class="bucket-tabs" role="tablist" aria-label="选品分区">
        <button v-for="b in buckets" :key="b.key" class="bucket-tab"
          :class="{ on: bucket === b.key }" :aria-pressed="bucket === b.key"
          @click="switchBucket(b.key)">
          <span>{{ b.label }}</span><em>{{ counts[b.key] || 0 }}</em>
        </button>
      </div>
      <div class="bucket-tools">
        <span class="result-count">当前命中 <b>{{ total }}</b></span>
        <span class="muted">第 {{ page }}/{{ pages }} 页</span>
        <el-badge :value="openQuestions" :hidden="!openQuestions" type="warning">
          <el-button size="small" @click="openQuestionDrawer">待确认清单</el-button>
        </el-badge>
      </div>
    </nav>

    <!-- ── 扫描条件与漏斗收纳为单行，可展开查看 ─────────── -->
    <section class="scan-strip">
      <div class="scan-summary">
        <span class="scan-kicker">本次扫描</span>
        <el-tag size="small" effect="plain" type="info">{{ run ? statusLabel(run.status) : '未选择任务' }}</el-tag>
        <span v-if="run" class="scan-context">
          {{ marketChips }} · {{ criteria.category === 'ALL' || !criteria.category ? '全类目' : criteria.category }} ·
          近 {{ criteria.listing_within_months || 3 }} 个月 · {{ criteria.price_min ?? '—' }}–{{ criteria.price_max ?? '—' }} USD
        </span>
        <span v-else class="scan-context muted">选择任务后显示扫描条件</span>
        <el-button size="small" text type="primary" @click="scanDetailsOpen = !scanDetailsOpen">
          {{ scanDetailsOpen ? '收起漏斗与条件' : '漏斗与完整条件' }}
        </el-button>
      </div>
      <div v-if="scanDetailsOpen" class="scan-details">
        <div class="scan-meta">
          <span class="muted">{{ run?.notes || '任务未填写备注' }}</span>
          <span class="muted">{{ run?.finished_at ? `完成于 ${fmt(run.finished_at)}` : '运行中或尚无完成时间' }}</span>
        </div>
        <div class="scan-flow">
          <div v-for="(f, i) in funnelView" :key="f.key" class="scan-stage" :class="{ zero: !f.value }"
            :title="f.hint">
            <b>{{ f.value ?? 0 }}</b><span>{{ f.label }}</span>
            <i v-if="i < funnelView.length - 1">›</i>
          </div>
        </div>
        <div class="chips scan-criteria">
          <span class="chip">站点 {{ marketChips }}</span>
          <span class="chip">类目 {{ criteria.category === 'ALL' || !criteria.category ? '全类目' : criteria.category }}</span>
          <span class="chip">近 {{ criteria.listing_within_months || 3 }} 个月上架</span>
          <span class="chip">售价 {{ criteria.price_min ?? '—' }}–{{ criteria.price_max ?? '—' }} USD</span>
          <span class="chip">发货 {{ (criteria.fulfillment || []).join(' / ') || '—' }}</span>
          <span class="chip">月销参考 ≥ {{ criteria.monthly_bought_min ?? '—' }}</span>
          <span class="chip">排序 {{ sortLabel }}</span>
        </div>
      </div>
    </section>

    <!-- ── 紧凑筛选栏 ───────────────────────────────────── -->
    <section class="cb-card filter-card">
      <div class="cb-card-head filter-head">
        <h3 class="cb-card-title">选品条件</h3>
        <span v-if="run" class="filter-context">{{ marketChips }} · {{ criteria.category === 'ALL' || !criteria.category ? '全类目' : criteria.category }}</span>
        <span v-else class="filter-context">选择任务后可筛选商品</span>
      </div>
      <div class="cb-card-body filter-body">
        <div class="filter-grid">
          <label class="fld">
            <span>站点</span>
            <el-select v-model="filters.market" size="small" clearable placeholder="全部" @change="applyFilters">
              <el-option v-for="(n, k) in facetList('market')" :key="k" :label="`${k}（${n}）`" :value="k" />
            </el-select>
          </label>
          <label class="fld">
            <span>类目</span>
            <el-select v-model="filters.category" size="small" clearable filterable placeholder="全部" @change="applyFilters">
              <el-option v-for="(n, k) in facetList('category')" :key="k" :label="`${k}（${n}）`" :value="k" />
            </el-select>
          </label>
          <label class="fld">
            <span>发货</span>
            <el-select v-model="filters.fulfillment" size="small" clearable placeholder="全部" @change="applyFilters">
              <el-option v-for="(n, k) in facetList('fulfillment')" :key="k"
                :label="`${fulfillmentLabel(String(k))}（${n}）`" :value="String(k)" />
            </el-select>
          </label>
          <label class="fld">
            <span>阶段</span>
            <el-select v-model="filters.stage" size="small" clearable placeholder="全部" @change="applyFilters">
              <el-option v-for="(n, k) in facetList('stage')" :key="k" :label="`${stageLabel(String(k))}（${n}）`" :value="String(k)" />
            </el-select>
          </label>
          <label class="fld">
            <span>净利率 ≥</span>
            <el-select v-model="filters.margin_min" size="small" clearable placeholder="不限" @change="applyFilters">
              <el-option label="≥ 30%（门槛）" :value="0.3" />
              <el-option label="≥ 35%" :value="0.35" />
              <el-option label="≥ 40%" :value="0.4" />
              <el-option label="< 30%（不达标）" :value="-1" />
            </el-select>
          </label>
          <label v-if="bucket === 'EXCLUDED'" class="fld">
            <span>排除原因</span>
            <el-select v-model="filters.exclude_code" size="small" clearable placeholder="全部" @change="applyFilters">
              <el-option v-for="(n, k) in facetList('exclude_code')" :key="k"
                :label="`${excludeLabel(String(k))}（${n}）`" :value="String(k)" />
            </el-select>
          </label>
          <label class="fld">
            <span>待确认</span>
            <el-select v-model="filters.has_questions" size="small" clearable placeholder="不限" @change="applyFilters">
              <el-option label="仅看有未决问题" :value="true" />
              <el-option label="仅看已清空问题" :value="false" />
            </el-select>
          </label>
          <label class="fld wide">
            <span>关键词</span>
            <el-input v-model="filters.keyword" size="small" clearable placeholder="标题 / ASIN / 品牌"
              @keyup.enter="applyFilters" @clear="applyFilters" />
          </label>
          <label class="fld">
            <span>排序</span>
            <el-select v-model="filters.sort" size="small" @change="applyFilters">
              <el-option label="默认（入库序）" value="" />
              <el-option label="净利率高→低" value="margin_desc" />
              <el-option label="净利率低→高" value="margin_asc" />
              <el-option label="月销参考高→低" value="bought_desc" />
              <el-option label="售价低→高" value="price_asc" />
              <el-option label="最近采集" value="collected_desc" />
            </el-select>
          </label>
          <div class="fld-actions">
            <el-button size="small" type="primary" @click="applyFilters">查询</el-button>
            <el-button size="small" @click="resetFilters">重置</el-button>
          </div>
        </div>
        <div class="filter-summary">
          <span>当前筛选命中 <b>{{ total }}</b> 个商品</span>
          <span v-if="activeFilterCount" class="pill">{{ activeFilterCount }} 个条件生效</span>
          <span v-else class="muted">未加筛选条件</span>
        </div>
      </div>
    </section>

    <!-- ── 商品卡片网格：结果作为页面主体 ───────────────── -->
    <section class="cb-card results-card">
      <div class="cb-card-head results-head">
        <div class="results-title">
          <h3 class="cb-card-title">{{ bucketLabel(bucket) }}商品</h3>
          <span class="muted">当前显示 {{ items.length }} / {{ total }} 条</span>
        </div>
        <div class="head-right">
          <span class="muted">{{ activeFilterCount ? `${activeFilterCount} 个筛选条件生效` : '全部条件' }}</span>
        </div>
      </div>
      <div class="cb-card-body" v-loading="loading">
        <EmptyState v-if="!items.length" :icon="emptyIcon"
          :title="emptyTitle" :description="emptyDesc">
          <el-button v-if="activeFilterCount" size="small" @click="resetFilters">清空筛选条件</el-button>
          <el-button v-else size="small" @click="reload">重新加载</el-button>
        </EmptyState>

        <div class="grid">
          <article v-for="it in items" :key="it.id" class="card" :class="it.bucket.toLowerCase()"
            @click="openItem(it.id)">
            <div class="card-top">
              <div class="thumb">
                <FileImage v-if="it.main_image_url" :url="it.main_image_url" :alt="it.title" />
                <span v-else class="thumb-txt">{{ (it.category || it.title || '#').slice(0, 1) }}</span>
              </div>
              <div class="meta">
                <div class="title" :title="it.title">{{ it.title }}</div>
                <div class="sub">
                  <span class="asin">{{ it.asin }}</span>
                  <span class="dot">·</span>
                  <span>{{ it.market }}</span>
                  <span class="dot">·</span>
                  <span>{{ it.category || '未分类' }}</span>
                  <span class="dot">·</span>
                  <span>{{ it.brand || '无品牌' }}</span>
                </div>
                <div class="sub">
                  <el-tag size="small" :type="it.fulfillment === 'FBA' ? 'success' : 'info'" effect="plain">
                    {{ fulfillmentLabel(it.fulfillment) }}</el-tag>
                  <span class="price">{{ it.currency === 'USD' ? '$' : '' }}{{ it.price ?? '—' }}
                    {{ it.currency !== 'USD' ? it.currency : '' }}</span>
                  <span class="bought" :title="'平台展示区间，不等于精确销量'">
                    {{ it.monthly_bought_text || '购买量未知' }}</span>
                  <span class="rank" v-if="it.rank">#{{ it.rank }}</span>
                </div>
              </div>
            </div>

            <div class="badges">
              <el-tag v-if="it.latest_cost?.margin != null" size="small"
                :type="it.latest_cost.passes_threshold ? 'success' : 'danger'" effect="dark">
                净利率 {{ pct(it.latest_cost.margin) }}</el-tag>
              <el-tooltip v-else-if="it.latest_cost?.missing_inputs?.length" placement="top"
                :content="'缺项：' + it.latest_cost.missing_inputs.join('、')">
                <el-tag size="small" type="warning" effect="plain">
                  未测算（缺 {{ it.latest_cost.missing_inputs.length }} 项）</el-tag>
              </el-tooltip>
              <el-tag v-else size="small" type="info">尚未测算</el-tag>

              <el-tag v-if="it.risk?.checked" size="small"
                :type="riskType(highest(it.risk))" effect="plain">
                风险 {{ levelLabel(highest(it.risk)) }}</el-tag>
              <el-tag v-else size="small" type="warning" effect="plain">未查风险</el-tag>

              <el-tag v-if="it.open_questions" size="small" type="warning" effect="dark">
                待确认 {{ it.open_questions }}</el-tag>
              <el-tag v-if="it.exclude_code" size="small" type="info" effect="plain">
                {{ excludeLabel(it.exclude_code) }}</el-tag>
              <el-tag v-if="it.last_decision" size="small"
                :type="it.last_decision === 'TRY' ? 'success' : 'info'" effect="dark">
                {{ decisionLabel(it.last_decision) }}</el-tag>
              <el-tooltip placement="top"
                :content="`${dataHubComparisonForItem(it).confirmed_1688_result_count || 0} 条已确认映射结果 · ${dataHubComparisonForItem(it).named_supplier_count || 0} 家有名称供应商（家数仅描述）`">
                <el-tag size="small" :type="dataHubComparisonTagType(it)" effect="plain">
                  1688 {{ dataHubComparisonStatusLabel(it) }}</el-tag>
              </el-tooltip>
            </div>

            <div v-if="it.exclude_reason" class="why exclude">
              <b>{{ stageLabel(it.stage) }}</b> · {{ it.exclude_reason }}</div>
            <div v-else-if="it.uncertainty_reason" class="why">
              <b>待确认</b> · {{ it.uncertainty_reason }}</div>
            <div v-else-if="it.ai_reason" class="why ai">AI 初筛：{{ it.ai_reason }}</div>

            <div class="card-foot">
              <span class="kv"><i>阶段</i>{{ stageLabel(it.stage) }}</span>
              <span class="kv"><i>采集</i>{{ fmt(it.collected_at) }}</span>
              <span class="open-link">详情 →</span>
            </div>
          </article>
        </div>

        <div v-if="pages > 1" class="pager">
          <el-pagination small background layout="prev, pager, next" :total="total"
            :page-size="pageSize" :current-page="page" @current-change="gotoPage" />
        </div>
      </div>
    </section>

    <!-- ── DataHub 已存 1688 货源对比 ────────────────────── -->
    <section class="cb-card datahub-panel">
      <div class="cb-card-head datahub-head">
        <div class="datahub-head-main">
          <div class="datahub-title-row">
          <h3 class="cb-card-title">1688 货源对比</h3>
            <el-tag size="small" type="info" effect="plain">DataHub 存档 · 自动读取</el-tag>
          </div>
          <div v-if="items.length" class="source-summary compact-source-summary">
            <span>本页 {{ dataHubComparisonStats.total }} 个商品</span>
            <el-tag size="small" type="success" effect="plain">≥3 条结果 {{ dataHubComparisonStats.ready }}</el-tag>
            <el-tag size="small" type="warning" effect="plain">不足 3 条 {{ dataHubComparisonStats.insufficient }}</el-tag>
            <el-tag size="small" type="info" effect="plain">无已确认映射 {{ dataHubComparisonStats.noMatch }}</el-tag>
          </div>
        </div>
        <div class="head-right">
          <span v-if="dataHubSourcingLoadedAt" class="muted">读取于 {{ fmt(dataHubSourcingLoadedAt) }}</span>
          <el-button size="small" text type="primary" @click="dataHubPanelOpen = !dataHubPanelOpen">
            {{ dataHubPanelOpen ? '收起明细' : '查看明细' }}
          </el-button>
          <el-button size="small" :loading="dataHubSourcingLoading" :disabled="!items.length"
            @click="refreshSavedDataHubSourcing">刷新存档</el-button>
        </div>
      </div>
      <div v-show="dataHubPanelOpen" class="cb-card-body" v-loading="dataHubSourcingLoading">
        <el-alert type="info" :closable="false" show-icon style="margin-bottom: 10px"
          title="当前列表商品载入时，自动批量读取本组织 DataHub 已存 1688 货源。只按 Amazon ASIN→商品身份→1688 的已确认映射关联；不发实时请求、不写入数据。目标为每个商品至少 3 条 1688 结果（不是 3 家供应商）；不足时展示实际结果并如实标记。测试数据及已排除商品跳过。页面报价仅为来源证据，不自动进入利润模型。" />
        <el-alert v-if="dataHubSourcingError" type="warning" :closable="false" show-icon
          style="margin-bottom: 10px" :title="dataHubSourcingError" />
        <el-table v-if="items.length" :data="items" row-key="id" size="small" stripe>
          <el-table-column type="expand">
            <template #default="{ row }">
              <div class="datahub-offer-expand">
                <template v-if="row.bucket === 'EXCLUDED'">
                  <span class="muted">商品已排除，跳过 DataHub 货源对比。</span>
                </template>
                <template v-else-if="row.contains_test_data">
                  <span class="warn-text">测试商品已排除，不用于生产货源对比。</span>
                </template>
                <template v-else-if="dataHubComparisonForItem(row).offers?.length">
                  <div class="muted datahub-expand-note">
                    已确认商品身份映射；{{ dataHubComparisonForItem(row).confirmed_1688_result_count }}/3 条 1688 结果 ·
                    {{ dataHubComparisonForItem(row).named_supplier_count || 0 }} 家有名称供应商（家数不参与门槛）。
                    供应商名称缺失的结果仍展示并计入结果数，但供货方待核；规格、套装件数、MOQ 与页面价仍须逐条人工核对。
                  </div>
                  <el-table :data="dataHubComparisonForItem(row).offers" size="small" border>
                    <el-table-column prop="supplier_name" label="供应商" min-width="170" show-overflow-tooltip>
                      <template #default="{ row: offer }">{{ offer.supplier_name || '供应商未知' }}</template>
                    </el-table-column>
                    <el-table-column label="页面展示价" width="125">
                      <template #default="{ row: offer }">{{ offer.unit_price == null ? '未知' : `${offer.unit_price} ${offer.currency || ''}` }}</template>
                    </el-table-column>
                    <el-table-column label="规格 / 件数" min-width="180">
                      <template #default="{ row: offer }">{{ offer.spec || '规格未知' }} · {{ offer.set_pieces || '件数未知' }} 件</template>
                    </el-table-column>
                    <el-table-column label="MOQ" width="90">
                      <template #default="{ row: offer }">{{ offer.moq ?? '未知' }}</template>
                    </el-table-column>
                    <el-table-column label="采集时间" width="150">
                      <template #default="{ row: offer }">{{ fmt(offer.quoted_at) }}</template>
                    </el-table-column>
                    <el-table-column label="身份 / 来源" width="160">
                      <template #default="{ row: offer }">
                        <el-tag size="small" type="success" effect="plain">身份映射已确认</el-tag>
                        <a v-if="safe1688Url(offer.url)" class="datahub-source-link"
                          :href="safe1688Url(offer.url)" target="_blank" rel="noopener noreferrer">打开 1688</a>
                        <span v-else class="muted">无来源链接</span>
                      </template>
                    </el-table-column>
                    <el-table-column label="说明" min-width="220" show-overflow-tooltip>
                      <template #default="{ row: offer }">{{ offer.note || '页面展示价，实际成交条件待核' }}</template>
                    </el-table-column>
                  </el-table>
                </template>
                <span v-else class="muted">
                  {{ dataHubComparisonForItem(row).status === 'TEST_DATA_ONLY_EXCLUDED'
                    ? '该商品对应的 DataHub 记录带测试标记，已排除。'
                    : '没有找到已确认映射的 DataHub 1688 货源；未按标题或类目猜配。' }}
                </span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="Amazon 商品" min-width="260">
            <template #default="{ row }">
              <b>{{ row.title || '标题未知' }}</b>
              <div class="muted">{{ row.asin }} · {{ row.market }} · {{ row.category || '类目未知' }}</div>
            </template>
          </el-table-column>
          <el-table-column label="1688 结果 / 供应商" width="190">
            <template #default="{ row }">
              <template v-if="row.bucket === 'EXCLUDED' || row.contains_test_data">—</template>
              <template v-else>
                <b>{{ dataHubComparisonForItem(row).confirmed_1688_result_count || 0 }}/3 条结果</b>
                <div class="muted">{{ dataHubComparisonForItem(row).named_supplier_count || 0 }} 家有名称供应商</div>
              </template>
            </template>
          </el-table-column>
          <el-table-column label="价格范围（按币种）" min-width="190">
            <template #default="{ row }">
              {{ row.bucket === 'EXCLUDED' || row.contains_test_data ? '—' : dataHubPriceRangeLabel(row) }}
            </template>
          </el-table-column>
          <el-table-column label="货源状态" width="190">
            <template #default="{ row }">
              <el-tag size="small" :type="dataHubComparisonTagType(row)" effect="plain">
                {{ dataHubComparisonStatusLabel(row) }}</el-tag>
              <div v-if="!row.contains_test_data && row.bucket !== 'EXCLUDED' && dataHubComparisonForItem(row).sample_shortfall"
                class="muted">还缺 {{ dataHubComparisonForItem(row).sample_shortfall }} 条结果</div>
            </template>
          </el-table-column>
        </el-table>
        <EmptyState v-else icon="ShoppingCart" title="当前页没有商品"
          description="选择一个选品任务或放宽筛选后，工作台会自动读取当前页商品对应的 DataHub 存档货源。" />
      </div>
    </section>

    <!-- ── 详情抽屉 ─────────────────────────────────────── -->
    <el-drawer v-model="detailDrawer" size="66%" :with-header="false">
      <div v-if="detail" class="detail">
        <header class="detail-head">
          <div>
            <h3>{{ detail.item.title }}</h3>
            <div class="sub">
              <span class="asin">{{ detail.item.asin }}</span> · {{ detail.item.market }} ·
              {{ detail.item.category }} · {{ detail.item.brand }} ·
              <a :href="detail.item.url" target="_blank" rel="noreferrer">商品链接</a> ·
              采集于 {{ fmt(detail.item.collected_at) }}
            </div>
          </div>
          <div class="detail-actions">
            <el-tag :type="bucketType(detail.item.bucket)">{{ bucketLabel(detail.item.bucket) }}</el-tag>
            <el-button size="small" @click="detailDrawer = false">关闭</el-button>
          </div>
        </header>

        <el-alert v-if="detail.item.contains_test_data" type="warning" :closable="false" show-icon
          title="含测试数据" style="margin-bottom: 10px"
          :description="'以下字段为测试值：' + (detail.flags.test_fields || []).join('、') + '；结论可追溯但不代表真实经营结果。'" />

        <el-alert v-if="detail.item.uncertainty_reason" type="warning" :closable="false" show-icon
          title="为什么在待确认区" :description="detail.item.uncertainty_reason" style="margin-bottom: 10px" />
        <el-alert v-if="detail.item.exclude_reason" type="info" :closable="false" show-icon
          :title="`为什么已排除（${excludeLabel(detail.item.exclude_code)}）`"
          :description="detail.item.exclude_reason" style="margin-bottom: 10px" />

        <el-descriptions :column="4" size="small" border class="head-desc">
          <el-descriptions-item label="售价">
            {{ detail.item.currency === 'USD' ? '$' : '' }}{{ detail.item.price ?? '—' }}
            {{ detail.item.currency !== 'USD' ? detail.item.currency : '' }}</el-descriptions-item>
          <el-descriptions-item label="发货">{{ fulfillmentLabel(detail.item.fulfillment) }}</el-descriptions-item>
          <el-descriptions-item label="月销参考">{{ detail.item.monthly_bought_text || '未知' }}</el-descriptions-item>
          <el-descriptions-item label="类目排名">{{ detail.item.rank ? '#' + detail.item.rank : '—' }}</el-descriptions-item>
          <el-descriptions-item label="上架日期">{{ detail.item.listing_date || '未采集到' }}</el-descriptions-item>
          <el-descriptions-item label="变体角色">
            {{ detail.item.variant_role }}<span v-if="!detail.item.variant_confirmed" class="warn-text">（归属未确认）</span>
          </el-descriptions-item>
          <el-descriptions-item label="阶段">{{ stageLabel(detail.item.stage) }}</el-descriptions-item>
          <el-descriptions-item label="AI 建议">
            {{ detail.item.ai_advice || '—' }}</el-descriptions-item>
        </el-descriptions>

        <el-tabs v-model="tab" class="detail-tabs">
          <!-- ① 采集快照 -->
          <el-tab-pane label="采集快照" name="origin">
            <el-alert type="info" :closable="false" show-icon style="margin-bottom: 8px"
              title="快照只记录「当次看到的指标」，不做差分当销量；采集失败如实标注，不用昨日值冒充。" />
            <div class="snap-chart">
              <span v-for="s in snapshotsAsc" :key="s.id" class="snap-bar"
                :class="{ bad: s.source_status !== 'OK' }"
                :title="`${s.snapshot_date} ${s.source_status} · 售价 ${s.price ?? '未取到'} · 排名 ${s.rank ?? '未取到'}`">
                <i :style="{ height: barHeight(s) + 'px' }" />{{ s.snapshot_date?.slice(5) }}
              </span>
            </div>
            <el-table :data="detail.snapshots" size="small" max-height="320">
              <el-table-column prop="snapshot_date" label="日期" width="110" />
              <el-table-column label="售价" width="100">
                <template #default="{ row }">{{ row.price ?? '—' }} {{ row.currency }}</template>
              </el-table-column>
              <el-table-column prop="monthly_bought_text" label="购买量" width="120" />
              <el-table-column prop="rank" label="排名" width="90" />
              <el-table-column label="采集状态" width="130">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.source_status === 'OK' ? 'success' : 'warning'">
                    {{ row.source_status }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="note" label="说明" min-width="180" show-overflow-tooltip />
            </el-table>
          </el-tab-pane>

          <!-- ② 货源核价 -->
          <el-tab-pane label="货源核价" name="sourcing">
            <div class="pane-head">
              <span class="muted">按实际单件成交价核价，不取页面最低展示价；套装/配件价不折算目标商品成本。</span>
              <el-button v-permission="buttonPermissionCode('/product-selection/workbench', 'manage-selection')" size="small" type="primary" @click="offerVisible = true">登记 1688 货源</el-button>
            </div>
            <EmptyState v-if="!detail.groups.sourcing.offers.length" icon="ShoppingCart"
              title="还没有货源记录" description="登记同款同规格的 1688 货源与单件成交价后才能测算 FBM/FBA 成本。" />
            <el-table v-else :data="detail.groups.sourcing.offers" size="small">
              <el-table-column prop="supplier_name" label="供应商" min-width="170" show-overflow-tooltip />
              <el-table-column prop="spec" label="规格" width="160" show-overflow-tooltip />
              <el-table-column prop="set_pieces" label="件数" width="56" />
              <el-table-column label="单件价" width="100">
                <template #default="{ row }">{{ row.unit_price }} {{ row.currency }}</template>
              </el-table-column>
              <el-table-column prop="price_condition" label="报价条件" min-width="150" show-overflow-tooltip />
              <el-table-column label="可比性" width="88">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.is_comparable ? 'success' : 'danger'">
                    {{ row.is_comparable ? '可比' : '不可比' }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="100">
                <template #default="{ row }">
                  <el-tag v-if="row.is_selected" size="small" type="success">采用中</el-tag>
                  <el-button v-else v-permission="buttonPermissionCode('/product-selection/workbench', 'manage-selection')" size="small" link type="primary" @click="selectOffer(row.id)">设为采用</el-button>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <!-- ③ 利润测算 -->
          <el-tab-pane label="利润测算" name="cost">
            <div class="pane-head">
              <span class="muted">FBM = 拿货价 + 头程 + 尾程 + 平台抽点；FBA 另加配送费、仓储分摊、广告预留。</span>
              <el-button v-permission="buttonPermissionCode('/product-selection/workbench', 'manage-selection')" size="small" type="primary" @click="openCostDialog">重新测算</el-button>
            </div>
            <EmptyState v-if="!detail.groups.cost.latest" icon="Money"
              title="还没有测算记录" description="先登记货源，再录入汇率/头程/尾程做一次测算；缺项会进待确认而不是按 0 计算。" />
            <template v-else>
              <div class="cost-card">
                <div class="cost-summary">
                  <div><span class="k">净利率</span>
                    <b :class="marginClass(detail.groups.cost.latest.margin)">
                      {{ pct(detail.groups.cost.latest.margin) }}</b></div>
                  <div><span class="k">总成本</span>
                    <b>{{ detail.groups.cost.latest.total_cost ?? '—' }} USD</b></div>
                  <div><span class="k">口径</span><b>{{ detail.groups.cost.latest.mode }}</b></div>
                  <div><span class="k">门槛</span><b>{{ pct(detail.groups.cost.latest.threshold) }}</b></div>
                  <div><span class="k">判定</span>
                    <el-tag size="small" :type="detail.groups.cost.latest.passes_threshold ? 'success' : 'danger'">
                      {{ detail.groups.cost.latest.passes_threshold ? '达标' : '不达标' }}</el-tag></div>
                </div>
                <el-alert v-if="detail.groups.cost.latest.missing_inputs?.length" type="warning"
                  :closable="false" show-icon
                  :title="'缺项未参与计算：' + detail.groups.cost.latest.missing_inputs.join('、')"
                  description="缺项时不给利润率，也不按 0 顶替；补齐后重新测算才会出结论。" />
                <el-table :data="detail.groups.cost.latest.parts || []" size="small" style="margin-top: 8px">
                  <el-table-column prop="label" label="成本项" min-width="180" />
                  <el-table-column label="原币金额" width="140">
                    <template #default="{ row }">
                      {{ num2(row.raw) }} <span class="muted">{{ row.currency }}</span></template>
                  </el-table-column>
                  <el-table-column label="折算售价币种" width="140">
                    <template #default="{ row }">{{ num2(row.converted) }}</template>
                  </el-table-column>
                  <el-table-column prop="mode" label="适用口径" width="100" />
                </el-table>
                <div class="rule-note">
                  汇率 {{ detail.groups.cost.latest.fx_rate ?? '—' }}
                  （{{ detail.groups.cost.latest.fx_source || '未记录来源' }}）·
                  规则版本 {{ detail.groups.cost.latest.rules?.version || '—' }} ·
                  在途上限 {{ detail.groups.cost.latest.transit_days_max || '—' }} 天 ·
                  {{ detail.groups.cost.latest.note }}
                </div>
              </div>
              <h4 class="sec">历史测算（只追加，不改写）</h4>
              <el-table :data="detail.groups.cost.models" size="small">
                <el-table-column prop="computed_at" label="测算时间" width="150">
                  <template #default="{ row }">{{ fmt(row.computed_at) }}</template>
                </el-table-column>
                <el-table-column prop="mode" label="口径" width="80" />
                <el-table-column prop="selling_price" label="售价" width="90" />
                <el-table-column prop="total_cost" label="总成本" width="100" />
                <el-table-column label="净利率" width="100">
                  <template #default="{ row }">
                    <span :class="marginClass(row.margin)">{{ pct(row.margin) }}</span></template>
                </el-table-column>
                <el-table-column label="缺项" min-width="160">
                  <template #default="{ row }">
                    <span v-if="row.missing_inputs?.length" class="warn-text">{{ row.missing_inputs.join('、') }}</span>
                    <span v-else class="muted">无</span>
                  </template>
                </el-table-column>
              </el-table>
            </template>
          </el-tab-pane>

          <!-- ④ 风险检查 -->
          <el-tab-pane label="商标专利" name="risk">
            <div class="pane-head">
              <span class="muted">检索结论是**线索**，不构成法律意见；UNKNOWN 必须人工判断后才能决策。</span>
              <el-button v-permission="buttonPermissionCode('/product-selection/workbench', 'manage-selection')" size="small" type="primary" @click="riskVisible = true">录入检索记录</el-button>
            </div>
            <EmptyState v-if="!detail.groups.risk.checks.length" icon="Warning"
              title="还没有做商标/专利检索" description="未检索的商品不应直接标记尝试，录入检索记录后再决策。" />
            <el-table v-else :data="detail.groups.risk.checks" size="small">
              <el-table-column label="类型" width="90">
                <template #default="{ row }">
                  {{ riskCheckTypeLabel(row.check_type) }}</template>
              </el-table-column>
              <el-table-column label="检索词" min-width="180" show-overflow-tooltip>
                <template #default="{ row }">{{ (row.query_terms || []).join('、') }}</template>
              </el-table-column>
              <el-table-column prop="source" label="来源" width="180" show-overflow-tooltip />
              <el-table-column label="相似度" width="90">
                <template #default="{ row }">
                  <el-tag size="small" :type="riskType(row.similarity_level)">
                    {{ levelLabel(row.similarity_level) }}</el-tag></template>
              </el-table-column>
              <el-table-column label="结论" width="90">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.conclusion === 'RISK' ? 'danger' : row.conclusion === 'CLEAR' ? 'success' : 'warning'">
                    {{ row.conclusion === 'RISK' ? '有线索' : row.conclusion === 'CLEAR' ? '未发现' : '存疑' }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="similarity_note" label="说明" min-width="200" show-overflow-tooltip />
              <el-table-column label="证据" width="80">
                <template #default="{ row }">
                  <a v-if="row.evidence_url" :href="row.evidence_url" target="_blank" rel="noreferrer">查看</a>
                  <span v-else class="muted">—</span>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <!-- ⑤ 待确认与决策 -->
          <el-tab-pane label="待确认与决策" name="decision">
            <h4 class="sec">待确认问题（{{ detail.groups.decision.questions.length }}）</h4>
            <EmptyState v-if="!detail.groups.decision.questions.length" icon="ChatDotRound"
              title="没有待确认问题" description="输入齐全、风险清晰，可以进入决策。" />
            <el-table v-else :data="detail.groups.decision.questions" size="small">
              <el-table-column prop="code" label="类型" width="180" show-overflow-tooltip />
              <el-table-column prop="question" label="问题" min-width="200" show-overflow-tooltip />
              <el-table-column prop="required_info" label="需补充" min-width="200" show-overflow-tooltip />
              <el-table-column label="状态" width="90">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.status === 'OPEN' ? 'warning' : 'success'">
                    {{ row.status === 'OPEN' ? '待确认' : '已关闭' }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="90">
                <template #default="{ row }">
                  <el-button v-if="row.status === 'OPEN'" v-permission="buttonPermissionCode('/product-selection/workbench', 'manage-selection')" size="small" link type="primary"
                    @click="resolve(row)">补充</el-button>
                </template>
              </el-table-column>
            </el-table>

            <div class="decide-bar">
              <span class="muted">决策校验：TRY 需填理由 + 未决问题为 0 + 最近测算达标；ABANDON 需填理由。</span>
              <div>
                <el-button v-permission="buttonPermissionCode('/product-selection/workbench', 'review-selection')" size="small" type="success" plain class="decide-btn" @click="decide('TRY')">标记尝试</el-button>
                <el-button v-permission="buttonPermissionCode('/product-selection/workbench', 'review-selection')" size="small" type="info" plain class="decide-btn" @click="decide('HOLD')">暂缓</el-button>
                <el-button v-permission="buttonPermissionCode('/product-selection/workbench', 'review-selection')" size="small" type="danger" plain class="decide-btn" @click="decide('ABANDON')">放弃</el-button>
                <el-button v-permission="buttonPermissionCode('/product-selection/workbench', 'review-selection')" size="small" @click="decide('RESTORE')">恢复复查</el-button>
                <el-button v-permission="buttonPermissionCode('/product-selection/workbench', 'manage-selection')" size="small" @click="recheck">价格复查</el-button>
              </div>
            </div>

            <h4 class="sec">决策历史（只追加）</h4>
            <el-timeline>
              <el-timeline-item v-for="h in detail.groups.decision.history" :key="h.id"
                :timestamp="fmt(h.decided_at)" placement="top">
                <b>{{ decisionLabel(h.decision) }}</b> · {{ h.operator_name || '—' }}
                <div class="muted">{{ h.reason }}</div>
                <div v-if="h.context" class="ctx">
                  当时：净利率 {{ pct(h.context.margin) }} · 口径 {{ h.context.mode || '—' }} ·
                  未决 {{ h.context.open_questions ?? '—' }} · 门槛 {{ pct(h.context.threshold) }}
                </div>
              </el-timeline-item>
            </el-timeline>
          </el-tab-pane>
        </el-tabs>
      </div>
    </el-drawer>

    <!-- 待确认清单 -->
    <el-drawer v-model="questionDrawer" title="待确认清单" size="52%">
      <el-table :data="questions" size="small">
        <el-table-column prop="code" label="类型" width="170" show-overflow-tooltip />
        <el-table-column label="商品" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">{{ row.item?.title }}</template>
        </el-table-column>
        <el-table-column prop="question" label="问题" min-width="220" show-overflow-tooltip />
        <el-table-column label="操作" width="80">
          <template #default="{ row }">
            <el-button v-permission="buttonPermissionCode('/product-selection/workbench', 'manage-selection')" size="small" link type="primary" @click="resolve(row)">补充</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-drawer>

    <!-- 测算弹窗（保留原有字段，最小改动） -->
    <el-dialog v-model="costVisible" title="利润测算" width="680px">
      <el-form :model="costForm" label-width="120px" size="small">
        <el-row :gutter="12">
          <el-col :span="12"><el-form-item label="发货模式">
            <el-radio-group v-model="costForm.mode">
              <el-radio-button value="FBM">FBM</el-radio-button>
              <el-radio-button value="FBA">FBA</el-radio-button>
            </el-radio-group></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="售价 USD">
            <el-input-number v-model="costForm.selling_price" :min="0" :step="0.5" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="汇率(1USD=¥)">
            <el-input-number v-model="costForm.fx_rate" :min="0" :step="0.01" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item label="拿货价 ¥">
            <el-input-number v-model="costForm.unit_cost" :min="0" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item :label="costForm.mode === 'FBA' ? '海运头程 ¥' : '头程运费 ¥'">
            <el-input-number v-model="costForm.first_leg" :min="0" /></el-form-item></el-col>
          <el-col v-if="costForm.mode === 'FBM'" :span="12"><el-form-item label="尾程运费 ¥">
            <el-input-number v-model="costForm.last_leg" :min="0" /></el-form-item></el-col>
          <template v-else>
            <el-col :span="12"><el-form-item label="配送费 USD">
              <el-input-number v-model="costForm.fulfillment_fee" :min="0" :step="0.1" /></el-form-item></el-col>
            <el-col :span="12"><el-form-item label="仓储分摊 ¥">
              <el-input-number v-model="costForm.storage_share" :min="0" /></el-form-item></el-col>
            <el-col :span="12"><el-form-item label="广告计划">
              <el-select v-model="costForm.ad_plan" style="width: 100%">
                <el-option label="不投广告（0）" value="NONE" />
                <el-option label="按售价 10% 预留" value="RESERVE_10PCT" />
                <el-option label="投放计划未定（→ 待确认）" value="UNKNOWN" />
              </el-select></el-form-item></el-col>
          </template>
          <el-col :span="12"><el-form-item label="平台抽点">
            <el-input-number v-model="costForm.platform_fee_rate" :min="0" :max="1" :step="0.01" /></el-form-item></el-col>
        </el-row>
        <el-alert type="info" :closable="false"
          title="任一项空着就会进入待确认，不会按 0 计算后宣布达标。" />
      </el-form>
      <template #footer>
        <el-button @click="costVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/product-selection/workbench', 'manage-selection')" type="primary" :loading="saving" @click="submitCost">测算</el-button>
      </template>
    </el-dialog>

    <!-- 货源弹窗 -->
    <el-dialog v-model="offerVisible" title="登记 1688 货源" width="560px">
      <el-form :model="offerForm" label-width="110px" size="small">
        <el-form-item label="供应商"><el-input v-model="offerForm.supplier_name" /></el-form-item>
        <el-form-item label="链接"><el-input v-model="offerForm.url" /></el-form-item>
        <el-form-item label="规格"><el-input v-model="offerForm.spec" /></el-form-item>
        <el-form-item label="套装件数"><el-input-number v-model="offerForm.set_pieces" :min="1" /></el-form-item>
        <el-form-item label="单件价 ¥"><el-input-number v-model="offerForm.unit_price" :min="0" /></el-form-item>
        <el-form-item label="报价条件"><el-input v-model="offerForm.price_condition" /></el-form-item>
        <el-form-item label="规格已核对">
          <el-switch v-model="offerForm.spec_matched" />
          <span class="muted" style="margin-left: 8px">未核对会生成待确认，不参与成本折算</span>
        </el-form-item>
        <el-form-item label="设为采用"><el-switch v-model="offerForm.is_selected" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="offerVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/product-selection/workbench', 'manage-selection')" type="primary" @click="submitOffer">保存</el-button>
      </template>
    </el-dialog>

    <!-- 风险录入 -->
    <el-dialog v-model="riskVisible" title="录入商标 / 专利检索记录" width="560px">
      <el-form :model="riskForm" label-width="110px" size="small">
        <el-form-item label="类型">
          <el-radio-group v-model="riskForm.check_type">
            <el-radio-button value="TRADEMARK">商标</el-radio-button>
            <el-radio-button value="PATENT">专利</el-radio-button>
            <el-radio-button value="CERTIFICATION">认证 / 安全</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="检索词"><el-input v-model="riskTerms" placeholder="逗号分隔" /></el-form-item>
        <el-form-item label="来源"><el-input v-model="riskForm.source" /></el-form-item>
        <el-form-item label="相似度">
          <el-select v-model="riskForm.similarity_level" style="width: 100%">
            <el-option v-for="l in ['NONE', 'LOW', 'MEDIUM', 'HIGH', 'UNKNOWN']" :key="l" :label="l" :value="l" />
          </el-select>
        </el-form-item>
        <el-form-item label="结论">
          <el-select v-model="riskForm.conclusion" style="width: 100%">
            <el-option label="发现线索 RISK" value="RISK" />
            <el-option label="未发现 CLEAR" value="CLEAR" />
            <el-option label="拿不准 UNKNOWN" value="UNKNOWN" />
          </el-select>
        </el-form-item>
        <el-form-item label="说明"><el-input v-model="riskForm.similarity_note" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="riskVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/product-selection/workbench', 'manage-selection')" type="primary" @click="submitRisk">保存</el-button>
      </template>
    </el-dialog>

    <!-- 现有商品管线的 Agent 综合筛选 -->
    <el-dialog v-model="screeningSetupVisible" title="运行商品选品 Agent" width="600px">
      <el-alert type="info" :closable="false" show-icon style="margin-bottom: 14px"
        title="默认扫描当前组织所选站点的全类目已存 ASIN，并逐条查找 DataHub 中已确认映射的 1688 货源；未确认映射保持待关联、不猜配。只读存档、不启动实时搜索，最终待运营审核。" />
      <el-form :model="screeningForm" label-width="110px" size="small">
        <el-form-item label="筛选请求"><el-input v-model="screeningForm.query" /></el-form-item>
        <el-form-item label="目标市场">
          <el-select v-model="screeningForm.market" style="width: 100%">
            <el-option label="美国 US" value="US" />
            <el-option label="英国 UK" value="UK" />
            <el-option label="加拿大 CA" value="CA" />
            <el-option label="德国 DE" value="DE" />
          </el-select>
        </el-form-item>
        <el-form-item label="目标类目">
          <el-input v-model="screeningForm.category" placeholder="留空表示全部类目" />
        </el-form-item>
        <el-form-item label="候选上限（0=全部）">
          <el-input-number v-model="screeningForm.max_items" :min="0" :max="5000" />
        </el-form-item>
        <el-form-item label="数据范围">
          <div>
            <el-radio-group v-model="screeningForm.scope">
              <el-radio-button value="ALL">全组织已存商品</el-radio-button>
              <el-radio-button value="RUN" :disabled="!runId">仅当前任务</el-radio-button>
            </el-radio-group>
            <div class="muted" style="margin-top: 6px">
              {{ screeningForm.scope === 'RUN'
                ? `仅任务：${run?.name || `#${runId}`}`
                : '按站点+ASIN 去重；默认覆盖该站点所有已存类目。' }}
            </div>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="screeningSetupVisible = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/product-selection/workbench', 'use-selection-agent')" type="primary" :loading="screeningLoading" :disabled="!canRunScreening"
          @click="runSelectionScreening">开始只读分析</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="screeningResultVisible" title="商品选品 Agent · 候选审核清单" width="1000px" top="5vh">
      <template v-if="screeningReport">
        <el-alert type="warning" :closable="false" show-icon style="margin-bottom: 12px"
          :title="screeningReport.summary || '候选分析已完成'" />
        <div class="screening-meta">
          <el-tag type="warning" effect="plain">等待运营审核</el-tag>
          <span>Agent run #{{ screeningRunId ?? '—' }}</span>
          <span>数据完整度均值 {{ screeningReport.data_completeness?.average_percent ?? 0 }}%</span>
          <span>候选 {{ screeningReport.candidate_list?.length || 0 }} 个</span>
        </div>
        <el-alert type="info" :closable="false" style="margin: 8px 0 12px"
          title="销量/竞品仅代表已存样本；DataHub 1688 报价仅在已确认身份映射时关联 ASIN，未确认的不猜配；规格与成交条件仍待人工核对，不直接用于利润模型。Agent 不会自动 TRY、ABANDON、采购或上架。" />
        <el-table :data="screeningReport.candidate_list || []" size="small" max-height="430" row-key="item_id">
          <el-table-column type="expand">
            <template #default="{ row }">
              <div class="screening-expand">
                <b>五维证据评估 · {{ row.dimensions?.framework || 'PRODUCT_OPPORTUNITY_5D_V1' }}</b>
                <div class="screening-5d-grid">
                  <section v-for="dimension in screeningDimensions(row)" :key="dimension.key">
                    <div class="screening-5d-head">
                      <b>{{ dimension.label }}</b>
                      <el-tag size="small" effect="plain" :type="screeningDimensionTagType(dimension.status)">
                        {{ screeningDimensionStatusLabel(dimension.status) }}
                      </el-tag>
                    </div>
                    <div>{{ dimension.summary || '暂无可用证据' }}</div>
                    <div v-if="dimension.key === 'supplier'" class="muted">
                      1688 结果 {{ dimension.evidence?.confirmed_1688_result_count ?? dimension.evidence?.['1688_result_count'] ?? 0 }}/{{ dimension.evidence?.required_1688_result_count ?? 3 }} 条 ·
                      {{ dimension.evidence?.sample_shortfall ? `还差 ${dimension.evidence.sample_shortfall} 条` : '达到至少 3 条样本门槛' }} ·
                      具名供应商 {{ dimension.evidence?.named_supplier_count ?? 0 }} 家（仅描述，家数不参与门槛） ·
                      报价不自动进入成本模型
                    </div>
                    <div v-if="dimension.key === 'dynamic_cost'" class="muted">
                      时效：{{ screeningDimensionStatusLabel(dimension.evidence?.freshness_status) }} ·
                      {{ dimension.evidence?.current_decision_usable ? '可供人工复核' : '时效未确认，不作当前利润结论' }}
                    </div>
                    <div v-if="dimension.missing_fields?.length" class="warn-text">待补：{{ dimension.missing_fields.join('、') }}</div>
                    <div v-if="dimension.observed_at" class="muted">观测时间：{{ fmt(dimension.observed_at) }}</div>
                    <div v-if="dimension.source" class="muted">来源：{{ dimension.source }}</div>
                    <div v-for="source in dimension.sources || []" :key="source.source_id" class="muted">
                      {{ source.source_name }} · {{ fmt(source.fetched_at) }}
                      <a v-if="source.reference" :href="source.reference" target="_blank" rel="noopener noreferrer">来源记录</a>
                    </div>
                  </section>
                </div>
                <b>推荐依据 / 待人工核实</b>
                <ul><li v-for="(reason, i) in row.recommendation_reasons || []" :key="i">{{ reason }}</li></ul>
                <div>缺失证据：{{ row.data_completeness?.missing_fields?.join('、') || '无' }}</div>
                <div class="screening-detail-grid">
                  <section>
                    <b>逐条 ASIN 的 1688 关联状态</b>
                    <div class="muted">{{ screeningDataHubLinkLabel(screeningSupplier(row.item_id).datahub_link_status) }}</div>
                    <div v-if="!screeningSupplier(row.item_id).offers?.length" class="muted">
                      {{ screeningSupplier(row.item_id).human_action || '无当前组织已存报价' }}
                    </div>
                    <div v-else-if="screeningSupplier(row.item_id).human_action" class="muted">
                      {{ screeningSupplier(row.item_id).human_action }}
                    </div>
                    <div v-for="offer in screeningSupplier(row.item_id).offers || []" :key="offer.offer_id" class="screening-evidence-row">
                      <div>
                        <el-tag size="small" effect="plain">{{ offer.source_label || '已存供应商报价' }}</el-tag>
                        <b>{{ offer.supplier_name || '供应商未知' }}</b> · {{ offer.unit_price == null ? '单价未知' : `${offer.unit_price} ${offer.currency || ''}` }}
                      </div>
                      <div v-if="offer.source_type === 'DATAHUB_1688_CONFIRMED_IDENTITY'" class="muted">
                        {{ offer.spec || '规格未记录' }} · {{ offer.set_pieces || '件数未知' }} 件 · 身份映射已确认；规格/件数/可比性仍待人工核对
                        <span v-if="offer.moq != null"> · MOQ {{ offer.moq }}</span>
                      </div>
                      <div v-else class="muted">
                        {{ offer.spec || '规格未记录' }} · {{ offer.set_pieces || '件数未知' }} 件 · {{ offer.spec_matched ? '规格标记已核对' : '规格待核对' }} · {{ offer.is_comparable ? '可比' : '不可比' }}
                      </div>
                      <div v-if="offer.note" class="muted">{{ offer.note }}</div>
                      <a v-if="offer.url" :href="offer.url" target="_blank" rel="noopener noreferrer">打开来源记录</a>
                    </div>
                  </section>
                  <section>
                    <b>利润 / 成本</b>
                    <div>{{ screeningProfit(row.item_id).status || 'NOT_COMPUTABLE' }} · 净利率 {{ pct(screeningProfit(row.item_id).margin) }}</div>
                    <div v-if="screeningProfit(row.item_id).missing_inputs?.length" class="warn-text">缺项：{{ screeningProfit(row.item_id).missing_inputs.join('、') }}</div>
                    <div v-for="(part, i) in screeningProfit(row.item_id).stored_result?.parts || []" :key="i" class="muted">
                      {{ part.label }}：{{ part.raw == null ? '未知' : `${part.raw} ${part.currency || ''}` }}
                    </div>
                    <div v-if="screeningProfit(row.item_id).cost_model_id" class="muted">成本模型 #{{ screeningProfit(row.item_id).cost_model_id }} · {{ fmt(screeningProfit(row.item_id).computed_at) }}</div>
                  </section>
                  <section>
                    <b>风险检查记录（非法律结论）</b>
                    <div v-for="entry in screeningRiskEntries(row.item_id)" :key="entry.key" class="screening-evidence-row">
                      <div>{{ entry.value.label }}：{{ screeningRiskLabel(entry.value.status) }}</div>
                      <div v-if="!entry.value.checks?.length" class="muted">未检查/无记录</div>
                      <div v-for="check in entry.value.checks || []" :key="check.check_id" class="muted">
                        {{ check.source || '来源未知' }} · {{ fmt(check.searched_at) }} · {{ check.conclusion || 'UNKNOWN' }}
                        <a v-if="check.evidence_url" :href="check.evidence_url" target="_blank" rel="noopener noreferrer">证据</a>
                      </div>
                    </div>
                  </section>
                  <section>
                    <b>竞品样本 / 历史快照</b>
                    <div class="muted">样本内其他 listing：{{ screeningCompetition(row.item_id).observed_other_listings_in_saved_sample ?? 0 }}（非市场总量） · 快照：{{ screeningCompetition(row.item_id).snapshot_history?.recent_snapshot_count ?? 0 }} 条</div>
                    <div v-for="peer in screeningCompetition(row.item_id).sample_competitors || []" :key="peer.asin" class="muted">
                      {{ peer.asin }} · {{ peer.title || '标题未知' }} · 排名 {{ peer.rank ?? '未知' }} · {{ peer.price == null ? '售价未知' : `${peer.price} ${peer.currency || ''}` }}
                    </div>
                  </section>
                </div>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="商品" min-width="240">
            <template #default="{ row }"><b>{{ row.title || '标题未知' }}</b><div class="muted">{{ row.asin }} · {{ row.category || '类目未知' }}</div></template>
          </el-table-column>
          <el-table-column label="售价 / 购买量" width="140">
            <template #default="{ row }"><div>{{ row.price == null ? '未知售价' : `${row.price} ${row.currency || ''}` }}</div><div class="muted">{{ row.monthly_bought?.source_text || '购买量未知' }}</div></template>
          </el-table-column>
          <el-table-column label="评分 / 初筛" width="170">
            <template #default="{ row }"><div>{{ row.score == null ? '评分未知' : row.score }}</div><el-tag size="small" :type="screeningRecommendationType(row.preliminary_recommendation)">{{ screeningRecommendationLabel(row.preliminary_recommendation) }}</el-tag></template>
          </el-table-column>
          <el-table-column label="利润率" width="100">
            <template #default="{ row }"><span :class="marginClass(row.margin)">{{ pct(row.margin) }}</span></template>
          </el-table-column>
          <el-table-column label="货源 / 风险" width="175">
            <template #default="{ row }"><div class="muted">{{ screeningSupplierLabel(row.supplier_status) }}</div><div class="muted">{{ (row.risk_statuses || []).map(screeningRiskLabel).join(' · ') || '风险未知' }}</div></template>
          </el-table-column>
          <el-table-column label="完整度" width="95">
            <template #default="{ row }"><el-tag size="small" type="info">{{ row.data_completeness?.percent ?? 0 }}%</el-tag></template>
          </el-table-column>
        </el-table>
        <div class="screening-foot">{{ screeningReport.review_gate?.human_checklist?.join(' · ') }}</div>
      </template>
      <template #footer>
        <el-button @click="screeningResultVisible = false">关闭</el-button>
        <router-link v-if="screeningRunId" :to="'/system/agent-runs'" class="agent-runs-link">查看 Agent 运行记录</router-link>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import FileImage from '@/components/FileImage.vue'
import StatTile from '@/components/StatTile.vue'
import EmptyState from '@/components/EmptyState.vue'
import { selectionApi, systemApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { buttonPermissionCode } from '@/router/menu'

const auth = useAuthStore()
const loading = ref(false)
const saving = ref(false)
const runs = ref<any[]>([])
const runId = ref<number | undefined>()
const run = ref<any>(null)
const overview = ref<any>(null)
const items = ref<any[]>([])
const questions = ref<any[]>([])
const bucket = ref('CANDIDATE')
const detail = ref<any>(null)
const detailDrawer = ref(false)
const questionDrawer = ref(false)
const tab = ref('origin')
const costVisible = ref(false)
const offerVisible = ref(false)
const riskVisible = ref(false)
const riskTerms = ref('')
const screeningSetupVisible = ref(false)
const screeningResultVisible = ref(false)
const screeningLoading = ref(false)
const screeningRunId = ref<number | undefined>()
const screeningReport = ref<any>(null)
const dataHubSourcingByItem = ref<Record<string, any>>({})
const dataHubSourcingLoading = ref(false)
const dataHubSourcingError = ref('')
const dataHubSourcingLoadedAt = ref('')
const dataHubPanelOpen = ref(false)
const scanDetailsOpen = ref(false)
let dataHubSourcingRequestId = 0
const screeningForm = ref<any>({
  query: '美国全类目商品选品筛查', market: 'US', category: '', max_items: 0, scope: 'ALL',
})
const canRunScreening = computed(() => auth.has('agent:selection') && auth.has('product:view'))

// 列表状态：筛选 + 分页 + 分面
const total = ref(0)
const page = ref(1)
const pageSize = ref(24)
const pages = ref(1)
const facets = ref<any>({})
const filters = ref<Record<string, any>>({
  market: '', category: '', fulfillment: '', stage: '', exclude_code: '',
  margin_min: '', has_questions: '', keyword: '', sort: ''
})

const buckets = [
  { key: 'CANDIDATE', label: '候选' },
  { key: 'PENDING', label: '待确认' },
  { key: 'EXCLUDED', label: '已排除' },
]
const counts = computed(() => overview.value?.counts?.buckets || {})
const dataHubComparisonStats = computed(() => {
  const active = items.value.filter((item) => !item.contains_test_data && item.bucket !== 'EXCLUDED')
  let ready = 0
  let insufficient = 0
  let noMatch = 0
  for (const item of active) {
    const status = dataHubSourcingByItem.value[String(item.id)]?.status
    if (status === 'READY_FOR_COMPARISON') ready += 1
    else if (status === 'INSUFFICIENT_1688_RESULTS') insufficient += 1
    else if (status === 'NO_CONFIRMED_LINKED_1688_OFFER' || status === 'TEST_DATA_ONLY_EXCLUDED') noMatch += 1
  }
  return { total: active.length, ready, insufficient, noMatch }
})
const criteria = computed(() => run.value?.criteria || {})
const openQuestions = computed(() => questions.value.length)

const sortLabel = computed(() => {
  const s = criteria.value.sort_by || criteria.value.sort
  return ({ bought_desc: '销量参考值降序', margin_desc: '利润率降序', trend_desc: '趋势降序' } as any)[s] || s || '—'
})
const marketChips = computed(() => {
  const m = criteria.value.market
  if (Array.isArray(m)) return m.join(' / ')
  return m || 'US'
})
const criteriaLabel = computed(() => `${criteria.value.listing_within_months || 3} 个月内上架 · 售价 ${criteria.value.price_min ?? '—'}–${criteria.value.price_max ?? '—'}`)
const totalInRun = computed(() => (counts.value.CANDIDATE || 0) + (counts.value.PENDING || 0) + (counts.value.EXCLUDED || 0))
const avgMargin = computed(() => {
  const ms = items.value.map((i) => i.latest_cost?.margin).filter((m: any) => m != null) as number[]
  if (!ms.length) return '—'
  return (ms.reduce((a, b) => a + b, 0) / ms.length * 100).toFixed(1) + '%'
})
const activeFilterCount = computed(() =>
  Object.entries(filters.value).filter(([k, v]) => k !== 'sort' && v !== '' && v !== null && v !== undefined).length)

// 漏斗：兼容两种历史键名（旧数据用 collected/profit_calculated…，新数据用 scanned/sourced…）
const funnelDecided = computed(() => funnelView.value[funnelView.value.length - 1]?.value ?? 0)
const funnelView = computed(() => {
  const f = run.value?.funnel || {}
  const pick = (...keys: string[]) => {
    for (const k of keys) if (f[k] != null) return f[k] as number
    return 0
  }
  const rows = [
    { key: 'collected', label: '采集', value: pick('scanned', 'collected'), hint: '按站点+关键词抓到的候选条目数' },
    { key: 'filtered', label: '参数筛选', value: pick('filtered'), hint: '价格/上架时间/类目等硬条件筛完剩下多少' },
    { key: 'ai_screened', label: 'AI 初筛', value: pick('ai_screened'), hint: 'AI 判 KEEP/UNSURE 的条数（AI 不参与打分）' },
    { key: 'sourcing', label: '同款核价', value: pick('sourced', 'sourcing'), hint: '找到同款同规格货源并核实的条数' },
    { key: 'profit', label: '利润测算', value: pick('profit_ok', 'profit_calculated'), hint: '输入齐全且净利率达标的条数' },
    { key: 'risk', label: '风险检查', value: pick('risk_cleared', 'risk_checked'), hint: '商标/专利检索后未发现线索的条数' },
    { key: 'decided', label: '人工结论', value: pick('decided'), hint: '运营给出 TRY/ABANDON 的条数' },
  ]
  const max = Math.max(...rows.map((r) => r.value), 1)
  return rows.map((r) => ({ ...r, pct: r.value / max }))
})

const snapshotsAsc = computed(() => [...(detail.value?.snapshots || [])].reverse())

const emptyIcon = computed(() => (activeFilterCount.value ? 'Filter' : 'Box'))
const emptyTitle = computed(() => {
  if (activeFilterCount.value) return '当前筛选条件下没有商品'
  if (!runs.value.length) return '还没有选品任务'
  return `「${bucketLabel(bucket.value)}」分区暂无商品`
})
const emptyDesc = computed(() => {
  if (activeFilterCount.value) return '尝试放宽净利率/类目/站点条件，或清空筛选重新查看。'
  if (!runs.value.length) {
    return '先建一个扫描任务，或导入演示数据：mysql ... < backend/seed/mysql-选品域-模拟数据.sql'
  }
  return bucket.value === 'CANDIDATE'
    ? '候选区只放「输入齐全 + 测算达标 + 风险清晰」的商品；补齐待确认项后会自动进来。'
    : bucket.value === 'PENDING'
      ? '这一区显示缺项/未查风险/拿不准的商品，点卡片可看待确认问题。'
      : '已排除的商品会写明原因（类目规则 / 毛利不达标 / 人工放弃）。'
})

const costForm = ref<any>({ mode: 'FBM', selling_price: 0, fx_rate: 7.15, unit_cost: undefined,
  first_leg: undefined, last_leg: undefined, fulfillment_fee: undefined,
  storage_share: undefined, ad_plan: 'NONE', platform_fee_rate: 0.15 })
const offerForm = ref<any>({ supplier_name: '', url: '', spec: '', set_pieces: 1, unit_price: undefined,
  price_condition: '一件代发，含税不含运费', spec_matched: true, is_selected: true })
const riskForm = ref<any>({ check_type: 'TRADEMARK', source: 'USPTO TESS', similarity_level: 'NONE',
  conclusion: 'CLEAR', similarity_note: '' })

const pct = (v: number | null | undefined) => (v == null ? '—' : (v * 100).toFixed(1) + '%')
const num2 = (v: number | null | undefined) => (v == null ? '—' : Number(v).toFixed(2))
const fmt = (s?: string) => (s ? String(s).replace('T', ' ').slice(0, 16) : '—')
const marginClass = (m: number | null) => (m == null ? '' : m >= 0.3 ? 'good' : 'bad')
const bucketLabel = (b: string) => (({ CANDIDATE: '候选', PENDING: '待确认', EXCLUDED: '已排除' } as any)[b] || b)
const bucketType = (b: string) => (({ CANDIDATE: 'success', PENDING: 'warning', EXCLUDED: 'info' } as any)[b] || 'info')
const statusLabel = (s: string) => (({ RUNNING: '运行中', COMPLETED: '已完成', FAILED: '失败' } as any)[s] || s)
const screeningRecommendationLabel = (s?: string) => (({
  PROMISING_PENDING_OPERATOR_REVIEW: '可优先人工评审',
  NEEDS_MORE_EVIDENCE_OR_OPERATOR_REVIEW: '待补证 / 复核',
  HARD_BLOCKED_BY_CURRENT_EVIDENCE: '当前风险/利润阻断',
  TEST_DATA_ONLY_NOT_PRODUCTION_READY: '仅模拟数据',
} as any)[s || ''] || s || '待人工复核')
const screeningRecommendationType = (s?: string) =>
  s === 'PROMISING_PENDING_OPERATOR_REVIEW' ? 'success' :
    s === 'HARD_BLOCKED_BY_CURRENT_EVIDENCE' ? 'danger' : 'warning'
const screeningSupplierLabel = (s?: string) => (({
  SELECTED_VERIFIED_OFFER: '已选规格可比报价',
  VERIFIED_OFFERS_NEED_OPERATOR_SELECTION: '有匹配报价待选',
  OFFERS_NEED_SPECIFICATION_REVIEW: '报价待核规格',
  DATABHUB_LINKED_OFFERS_NEED_SPECIFICATION_REVIEW: 'DataHub 1688 已关联，规格待核',
  DATABHUB_TEST_DATA_EXCLUDED: 'DataHub 1688 测试数据已排除',
  NO_STORED_OFFER: '无已存/已确认映射报价',
} as any)[s || ''] || s || '货源未知')
const screeningDataHubLinkLabel = (s?: string) => (({
  CONFIRMED_LINKED_OFFERS: 'DataHub：找到已确认映射的 1688 货源；规格仍待人工核对',
  TEST_DATA_ONLY_EXCLUDED: 'DataHub：对应记录带测试标记，已排除',
  NO_CONFIRMED_LINKED_1688_OFFER: 'DataHub：没有已确认映射的 1688 货源',
} as any)[s || ''] || 'DataHub：映射状态未知')
const dataHubComparisonForItem = (item: any) => {
  if (item?.contains_test_data) return {
    status: 'ITEM_TEST_DATA_EXCLUDED', required_1688_result_count: 3,
    confirmed_1688_result_count: 0, named_supplier_count: 0, sample_shortfall: 0, offers: [],
    price_ranges_by_currency: {},
  }
  if (item?.bucket === 'EXCLUDED') return {
    status: 'ITEM_EXCLUDED', required_1688_result_count: 3,
    confirmed_1688_result_count: 0, named_supplier_count: 0, sample_shortfall: 0, offers: [],
    price_ranges_by_currency: {},
  }
  return dataHubSourcingByItem.value[String(item?.id)] || {
    status: 'LOOKUP_PENDING', required_1688_result_count: 3,
    confirmed_1688_result_count: 0, named_supplier_count: 0, sample_shortfall: 0, offers: [],
    price_ranges_by_currency: {},
  }
}
const dataHubComparisonStatusLabel = (item: any) => {
  const comparison = dataHubComparisonForItem(item)
  if (comparison.status === 'READY_FOR_COMPARISON') return '结果样本足（≥3 条）'
  if (comparison.status === 'INSUFFICIENT_1688_RESULTS')
    return `结果不足（${comparison.confirmed_1688_result_count}/3 条）`
  if (comparison.status === 'TEST_DATA_ONLY_EXCLUDED') return '测试货源已排除'
  if (comparison.status === 'NO_CONFIRMED_LINKED_1688_OFFER') return '无已确认映射'
  if (comparison.status === 'ITEM_TEST_DATA_EXCLUDED') return '测试商品已排除'
  if (comparison.status === 'ITEM_EXCLUDED') return '已排除，跳过'
  return dataHubSourcingError.value ? '读取失败' : '读取中'
}
const dataHubComparisonTagType = (item: any) => {
  const status = dataHubComparisonForItem(item).status
  if (status === 'READY_FOR_COMPARISON') return 'success'
  if (status === 'INSUFFICIENT_1688_RESULTS' || status === 'TEST_DATA_ONLY_EXCLUDED' ||
      status === 'ITEM_TEST_DATA_EXCLUDED') return 'warning'
  if (status === 'ITEM_EXCLUDED') return 'info'
  return 'info'
}
const dataHubPriceRangeLabel = (item: any) => {
  const ranges = dataHubComparisonForItem(item).price_ranges_by_currency || {}
  const parts = Object.entries(ranges).map(([currency, raw]: [string, any]) =>
    `${raw.min}–${raw.max} ${currency}（中位 ${raw.median}）`)
  return parts.join(' / ') || '价格未知'
}
const safe1688Url = (raw?: string) => {
  if (!raw) return ''
  try {
    const url = new URL(raw)
    const host = url.hostname.toLowerCase()
    return (url.protocol === 'https:' || url.protocol === 'http:') &&
      (host === '1688.com' || host.endsWith('.1688.com')) ? url.href : ''
  } catch { return '' }
}
const screeningRiskLabel = (s?: string) => (({
  NOT_CHECKED: '未检查', RISK_FLAG: '有风险线索',
  RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW: '记录未见线索（待人工复核）',
  INCOMPLETE_OR_UNKNOWN: '结果不完整/未知',
} as any)[s || ''] || s || '未知')
const screeningSupplier = (itemId: number | string) =>
  screeningReport.value?.supplier_matches?.by_item?.[String(itemId)] || {}
const screeningProfit = (itemId: number | string) =>
  screeningReport.value?.profit_analysis?.by_item?.[String(itemId)] || {}
const screeningCompetition = (itemId: number | string) =>
  screeningReport.value?.competition_analysis?.by_item?.[String(itemId)] || {}
const screeningDimensions = (row: any) => {
  const dimensions = row?.dimensions || {}
  const definitions = [
    ['market_demand', '市场需求'], ['competition', '竞争格局'], ['supplier', '供应商'],
    ['dynamic_cost', '动态成本'], ['product_risk', '商品风险'],
  ]
  return definitions.map(([key, label]) => ({ key, label, ...(dimensions[key] || {}) }))
}
const screeningDimensionStatusLabel = (s?: string) => (({
  OBSERVED: '已观察', UNKNOWN: '未知', NO_EVIDENCE: '无证据',
  INSUFFICIENT_1688_RESULTS: '1688 样本不足',
  THREE_OR_MORE_1688_RESULTS_NEED_VERIFICATION: '达到 3 条，待核验',
  NO_1688_RESULTS_WORKBENCH_QUOTES_ONLY: '仅有工作台报价，无映射结果',
  NO_1688_RESULTS_OTHER_OFFERS_ONLY: '仅有其他报价来源',
  CURRENT_PRICE_MODEL_WITHIN_VALIDITY: '模型/汇率在有效期内',
  CURRENT_PRICE_MODEL_FRESHNESS_UNCONFIRMED: '成本/汇率时效未确认',
  COMPLETE_CURRENT_PRICE: '当前售价成本模型完整',
  STALE_COST_CONTEXT: '成本模型已过期', FUTURE_DATED_COST_CONTEXT: '成本日期异常',
  STALE_MARKET_OR_COST_CONTEXT: '现价/成本口径不匹配',
  PENDING_MISSING_INPUTS: '成本模型缺项', TEST_DATA_NOT_ELIGIBLE: '测试成本不用于生产',
  NOT_COMPUTABLE: '无法计算', STALE: '已过期', FUTURE_DATED: '日期异常', RISK_FLAG: '有风险线索',
  RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW: '记录未见线索，待人工复核',
  INCOMPLETE_OR_UNKNOWN: '不完整/未知', NOT_CHECKED: '未检查',
  SOURCE_RECORDED_UNSTRUCTURED: '仅有来源，缺结构化证据',
  SOURCE_RECORDED_NO_STRUCTURED_QUOTES: '仅有来源，缺结构化报价',
} as any)[s || ''] || s || '未知')
const screeningDimensionTagType = (s?: string) => {
  if (s === 'RISK_FLAG' || s === 'STALE' || s === 'FUTURE_DATED' ||
      s === 'STALE_COST_CONTEXT' || s === 'FUTURE_DATED_COST_CONTEXT') return 'danger'
  if (s === 'OBSERVED' || s === 'CURRENT_PRICE_MODEL_WITHIN_VALIDITY' ||
      s === 'RECORDED_CLEAR_REQUIRES_HUMAN_REVIEW') return 'success'
  if (s === 'INSUFFICIENT_1688_RESULTS' || s === 'THREE_OR_MORE_1688_RESULTS_NEED_VERIFICATION' ||
      s === 'INCOMPLETE_OR_UNKNOWN' || s === 'CURRENT_PRICE_MODEL_FRESHNESS_UNCONFIRMED' ||
      s === 'NO_1688_RESULTS_WORKBENCH_QUOTES_ONLY' || s === 'NO_1688_RESULTS_OTHER_OFFERS_ONLY' ||
      s === 'PENDING_MISSING_INPUTS' || s === 'TEST_DATA_NOT_ELIGIBLE' ||
      s === 'STALE_MARKET_OR_COST_CONTEXT') return 'warning'
  return 'info'
}
const screeningRiskEntries = (itemId: number | string) =>
  Object.entries(screeningReport.value?.risk_report?.by_item?.[String(itemId)]?.required_checks || {})
    .map(([key, value]) => ({ key, value: value as any }))
const stageLabel = (s: string) => (({
  CRAWLED: '已采集', FILTERED: '参数筛选', AI_SCREENED: 'AI 初筛', SOURCING: '同款核价',
  PROFIT: '利润测算', RISK: '风险检查', REVIEW: '待审核', DECIDED: '已定论'
} as any)[s] || s)
const fulfillmentLabel = (f?: string) => (({ FBA: 'FBA', FBM: 'FBM', UNKNOWN: '未知' } as any)[f || ''] || f || '未知')
const decisionLabel = (d: string) => (({ TRY: '决定尝试', ABANDON: '放弃', RESTORE: '恢复复查', HOLD: '暂缓' } as any)[d] || d)
const levelLabel = (l?: string) => (({ NONE: '无', LOW: '低', MEDIUM: '中', HIGH: '高', UNKNOWN: '存疑',
  NOT_CHECKED: '未查' } as any)[l || ''] || l || '未查')
const riskType = (l?: string) => (l === 'HIGH' ? 'danger' : l === 'MEDIUM' ? 'warning' : l === 'LOW' ? 'warning' : 'success')
const riskCheckTypeLabel = (t?: string) => (({
  TRADEMARK: '商标', PATENT: '专利/外观专利', CERTIFICATION: '认证/安全/法规',
  REGULATORY: '认证/安全/法规', SAFETY: '认证/安全',
} as any)[t || ''] || t || '未知检查')
const excludeLabel = (c: string) => (({ APPAREL: '服装', BAG: '箱包', JERSEY: '球衣', FURNITURE: '家具',
  BULKY: '大件重货', BRAND_RISK: '品牌风险', PROHIBITED_SUSPECT: '疑似违禁', LOW_MARGIN: '利润不足',
  IP_RISK: '知识产权风险', MANUAL: '人工放弃' } as any)[c] || c)
const highest = (risk: any) => {
  const order = ['HIGH', 'MEDIUM', 'LOW', 'NONE']
  const levels = risk?.levels || []
  return order.find((l) => levels.includes(l)) || (levels.length ? levels[0] : 'NOT_CHECKED')
}
const barHeight = (s: any) => Math.min(30, Math.max(4, ((s.price || 20) - 15) * 3))
const facetList = (key: string) => (facets.value?.[key] || {})

async function runSelectionScreening() {
  if (!canRunScreening.value) {
    ElMessage.error('需要 Agent 选品与商品查看权限')
    return
  }
  screeningLoading.value = true
  try {
    const { scope, ...formPayload } = screeningForm.value
    const result: any = await systemApi.runAgent('product_selection', {
      action: 'screen_market',
      payload: {
        ...formPayload,
        run_id: scope === 'RUN' ? (runId.value || undefined) : undefined,
        include_test_data: false,
      },
    })
    screeningRunId.value = result?.run_id
    screeningReport.value = result?.data || {}
    screeningSetupVisible.value = false
    screeningResultVisible.value = true
    if (result?.requires_human_confirm !== true || screeningReport.value?.review_gate?.requires_human_confirm !== true) {
      ElMessage.warning('分析结果未通过人工审核闸门校验，请勿据此作最终选品决定。')
    } else {
      ElMessage.success(`候选分析完成：${screeningReport.value?.candidate_list?.length || 0} 个候选待审核`)
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || e?.message || 'Agent 分析失败')
  } finally {
    screeningLoading.value = false
  }
}

async function reload() {
  loading.value = true
  try {
    const ov = await selectionApi.workspace(runId.value)
    overview.value = ov
    run.value = ov.run
    runId.value = ov.run?.id
    // 任务列表和待确认问题与首屏概览**并行**拉取。
    // 后端数据库在公网隧道上（单次往返约 1 秒），串行 4 个请求会让首屏
    // 等待 60 秒以上而超时；并行后是最慢那个请求的耗时。
    const [runsRes, questionsRes] = await Promise.all([
      selectionApi.runs(),
      selectionApi.questions('OPEN', runId.value),
    ])
    runs.value = runsRes
    questions.value = questionsRes
    page.value = 1
    await loadItems()
  } finally {
    loading.value = false
  }
}
async function loadItems() {
  loading.value = true
  try {
    const f = filters.value
    const marginMin = f.margin_min === '' ? undefined : Number(f.margin_min)
    const r = await selectionApi.items({
      run_id: runId.value,
      bucket: bucket.value,
      keyword: f.keyword || undefined,
      market: f.market || undefined,
      category: f.category || undefined,
      fulfillment: f.fulfillment || undefined,
      stage: f.stage || undefined,
      exclude_code: f.exclude_code || undefined,
      // 「不达标」用 margin_max 表达，其余走 margin_min
      margin_min: marginMin != null && marginMin >= 0 ? marginMin : undefined,
      margin_max: marginMin === -1 ? 0.2999 : undefined,
      has_questions: f.has_questions === '' ? undefined : f.has_questions,
      sort: f.sort || undefined,
      page: page.value,
      page_size: pageSize.value,
      facets: true,
    })
    items.value = r.items || []
    total.value = r.total || 0
    pages.value = r.pages || 1
    facets.value = r.facets || {}
    void loadSavedDataHubSourcing(items.value)
  } finally {
    loading.value = false
  }
}
async function loadSavedDataHubSourcing(rows: any[] = items.value) {
  const requestId = ++dataHubSourcingRequestId
  const skipped: Record<string, any> = {}
  const eligibleIds: number[] = []
  for (const item of rows || []) {
    if (item?.contains_test_data) {
      skipped[String(item.id)] = { status: 'ITEM_TEST_DATA_EXCLUDED', offers: [] }
    } else if (item?.bucket === 'EXCLUDED') {
      skipped[String(item.id)] = { status: 'ITEM_EXCLUDED', offers: [] }
    } else if (item?.id != null) {
      eligibleIds.push(Number(item.id))
    }
  }
  dataHubSourcingByItem.value = skipped
  dataHubSourcingError.value = ''
  if (!eligibleIds.length) {
    dataHubSourcingLoading.value = false
    dataHubSourcingLoadedAt.value = new Date().toISOString()
    return
  }
  dataHubSourcingLoading.value = true
  try {
    const result: any = await selectionApi.dataHubSavedSourcing([...new Set(eligibleIds)])
    if (requestId !== dataHubSourcingRequestId) return
    dataHubSourcingByItem.value = { ...skipped, ...(result?.by_item || {}) }
    dataHubSourcingLoadedAt.value = new Date().toISOString()
  } catch (e: any) {
    if (requestId !== dataHubSourcingRequestId) return
    dataHubSourcingError.value = e?.response?.data?.detail || e?.response?.data?.message ||
      e?.message || 'DataHub 存档读取失败'
  } finally {
    if (requestId === dataHubSourcingRequestId) dataHubSourcingLoading.value = false
  }
}
function refreshSavedDataHubSourcing() {
  void loadSavedDataHubSourcing(items.value)
}
function applyFilters() {
  page.value = 1
  loadItems()
}
function resetFilters() {
  filters.value = { market: '', category: '', fulfillment: '', stage: '', exclude_code: '',
    margin_min: '', has_questions: '', keyword: '', sort: '' }
  page.value = 1
  loadItems()
}
function switchBucket(k: string) {
  bucket.value = k
  page.value = 1
  loadItems()
}
function gotoPage(p: number) {
  page.value = p
  loadItems()
}
async function openItem(id: number) {
  detail.value = await selectionApi.item(id)
  tab.value = 'origin'
  detailDrawer.value = true
}
function openCostDialog() {
  const m = detail.value?.groups?.cost?.latest
  costForm.value = {
    mode: m?.mode || detail.value?.item?.fulfillment || 'FBM',
    selling_price: m?.selling_price ?? detail.value?.item?.price ?? 0,
    fx_rate: m?.fx_rate ?? 7.15,
    unit_cost: m?.unit_cost ?? undefined,
    first_leg: m?.first_leg ?? undefined,
    last_leg: m?.last_leg ?? undefined,
    fulfillment_fee: m?.fulfillment_fee ?? undefined,
    storage_share: m?.storage_share ?? undefined,
    ad_plan: m?.ad_reserve ? 'RESERVE_10PCT' : 'NONE',
    platform_fee_rate: m?.platform_fee_rate ?? 0.15
  }
  costVisible.value = true
}
async function openQuestionDrawer() {
  questionDrawer.value = true
}
async function submitCost() {
  saving.value = true
  try {
    const r = await selectionApi.computeProfit(detail.value.item.id, costForm.value)
    ElMessage.success(r?.message || '已测算')
    costVisible.value = false
    await openItem(detail.value.item.id)
    await loadItems()
    questions.value = await selectionApi.questions('OPEN', runId.value)
    await refreshOverview()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '测算失败')
  } finally { saving.value = false }
}
async function submitOffer() {
  try {
    await selectionApi.addOffer(detail.value.item.id, offerForm.value)
    ElMessage.success('货源已登记')
    offerVisible.value = false
    await openItem(detail.value.item.id)
    await loadItems()
  } catch (e: any) { ElMessage.error(e?.response?.data?.message || '保存失败') }
}
async function selectOffer(id: number) {
  await selectionApi.selectOffer(detail.value.item.id, id)
  await openItem(detail.value.item.id)
}
async function submitRisk() {
  try {
    await selectionApi.addRisk(detail.value.item.id, {
      ...riskForm.value, query_terms: riskTerms.value.split(',').map((s) => s.trim()).filter(Boolean),
    })
    ElMessage.success('风险记录已保存（线索，不是法律结论）')
    riskVisible.value = false
    await openItem(detail.value.item.id)
    await loadItems()
    await refreshOverview()
  } catch (e: any) { ElMessage.error(e?.response?.data?.message || '保存失败') }
}
async function resolve(row: any) {
  const { value } = await ElMessageBox.prompt(`补充信息（${row.code}）`, row.required_info || '请补充', {
    inputPlaceholder: '说明核实结果', confirmButtonText: '关闭事项',
  } as any)
  if (!value) return
  await selectionApi.resolveQuestion(row.id, value)
  ElMessage.success('已关闭待确认事项')
  questions.value = await selectionApi.questions('OPEN', runId.value)
  if (detailDrawer.value) await openItem(detail.value.item.id)
  await loadItems()
  await refreshOverview()
}
async function decide(decision: string) {
  const { value } = await ElMessageBox.prompt(
    decision === 'TRY' ? '为什么值得尝试？（将成为可追溯的判断依据）' : '说明理由', '决策',
    { inputPlaceholder: '例如：利润 36%，体积小，货源稳定，小批量试单' } as any)
  if (!value) return
  try {
    await selectionApi.decideItem(detail.value.item.id, decision, value)
    ElMessage.success('决策已记录')
    await openItem(detail.value.item.id)
    await loadItems()
    questions.value = await selectionApi.questions('OPEN', runId.value)
    await refreshOverview()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '操作被拒绝')
  }
}
async function recheck() {
  const { value } = await ElMessageBox.prompt('新的售价（USD），用于粗算是否能重新达标', '价格复查', {
    inputValue: String(detail.value?.item?.price ?? ''),
  } as any)
  if (!value) return
  try {
    const r: any = await selectionApi.recheck(detail.value.item.id, Number(value))
    ElMessage.success(r?.message || `粗算净利率 ${pct(r?.data?.rough_margin)}（历史成本不改写）`)
    await openItem(detail.value.item.id)
    await loadItems()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '复查失败')
  }
}
async function refreshOverview() {
  const ov = await selectionApi.workspace(runId.value)
  overview.value = ov
  run.value = ov.run
}

onMounted(reload)
</script>

<style scoped>
.kpi-row { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px; margin-bottom: 10px; }
.wb .kpi-row :deep(.cb-stat) { min-height: 98px; padding: 11px 13px; gap: 10px; }
.wb .kpi-row :deep(.cb-stat-tile) { width: 36px; height: 36px; flex-basis: 36px; border-radius: 11px; font-size: 17px; }
.wb .kpi-row :deep(.cb-stat-value) { font-size: 22px; margin-top: 2px; }
.wb .kpi-row :deep(.cb-stat-sub) { display: -webkit-box; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; font-size: 10.5px; line-height: 1.35; }
@media (max-width: 1120px) { .kpi-row { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
@media (max-width: 680px) { .kpi-row { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 420px) { .kpi-row { grid-template-columns: 1fr; } }

.workspace-nav { display: flex; align-items: center; justify-content: space-between; gap: 14px;
  min-height: 44px; margin-bottom: 8px; padding: 0 2px; border-bottom: 1px solid #e7edf5; }
.bucket-tabs { display: flex; align-items: stretch; gap: 18px; min-width: 0; overflow-x: auto; }
.bucket-tab { display: inline-flex; align-items: center; gap: 7px; flex: 0 0 auto; border: 0;
  border-bottom: 2px solid transparent; margin-bottom: -1px; padding: 10px 3px 9px; background: transparent;
  color: #59677c; font: inherit; font-size: 13px; cursor: pointer; white-space: nowrap; }
.bucket-tab:hover { color: #2f5fd0; }
.bucket-tab.on { color: #2f5fd0; border-bottom-color: #3974f6; font-weight: 650; }
.bucket-tab em { min-width: 16px; color: #566a8b; font-size: 11px; font-style: normal; font-weight: 600; text-align: center; }
.bucket-tab.on em { color: #2f5fd0; }
.bucket-tools { display: flex; align-items: center; gap: 10px; white-space: nowrap; }
.result-count { color: #6b7789; font-size: 12px; }
.result-count b { color: #1e2a3d; font-size: 13px; }

.scan-strip { margin-bottom: 9px; border: 1px solid #e6ebf3; border-radius: 9px; background: #fafcff; }
.scan-summary { display: flex; align-items: center; gap: 9px; min-height: 42px; padding: 5px 11px; }
.scan-kicker { color: #4d5c72; font-size: 12px; font-weight: 650; white-space: nowrap; }
.scan-context { flex: 1; min-width: 100px; overflow: hidden; color: #65738a; font-size: 11.5px; text-overflow: ellipsis; white-space: nowrap; }
.scan-details { padding: 8px 11px 10px; border-top: 1px solid #e9edf4; }
.scan-meta { display: flex; justify-content: space-between; gap: 10px; margin-bottom: 5px; }
.scan-flow { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); align-items: center; }
.scan-stage { position: relative; display: flex; flex-direction: column; align-items: center; gap: 1px; padding: 3px 5px; }
.scan-stage b { color: #26364d; font-size: 15px; font-variant-numeric: tabular-nums; }
.scan-stage span { color: #718097; font-size: 10.5px; text-align: center; }
.scan-stage.zero b { color: #b9c0cc; }
.scan-stage i { position: absolute; top: 7px; right: -4px; color: #bdc9da; font-size: 16px; font-style: normal; }

.chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
.chip { font-size: 11px; padding: 3px 9px; border-radius: 999px; background: #eef2f9; color: #3c4a5f; }
.chip.ghost { background: #f7f8fa; color: #8a94a6; }
.scan-criteria { margin: 6px 0 0; }

.filter-card { margin-bottom: 10px; }
.filter-head { padding: 10px 14px 2px; }
.filter-context { margin-left: auto; color: #728098; font-size: 11.5px; }
.filter-body { padding: 7px 14px 11px; }
.filter-grid { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 8px 10px; align-items: end; }
@media (max-width: 1500px) { .filter-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); } }
@media (max-width: 760px) { .filter-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px; } }
.fld { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.fld > span { color: #7b8697; font-size: 10.5px; }
.fld.wide { grid-column: span 2; }
.fld-actions { display: flex; align-items: center; gap: 6px; }
.filter-summary { display: flex; align-items: center; gap: 10px; margin-top: 7px;
  color: #5a6577; font-size: 11.5px; }
.pill { padding: 2px 8px; border-radius: 999px; background: #e8f0ff; color: #2f5fd0; }
@media (max-width: 560px) {
  .workspace-nav { align-items: flex-start; flex-direction: column; gap: 3px; padding-bottom: 7px; }
  .bucket-tools { width: 100%; justify-content: flex-end; }
  .scan-summary { flex-wrap: wrap; }
  .scan-context { order: 1; flex-basis: 100%; }
  .scan-summary .el-button { margin-left: auto; }
  .scan-flow { grid-template-columns: repeat(4, minmax(0, 1fr)); row-gap: 4px; }
}

.tabs { display: flex; gap: 6px; }
.tab { border: 1px solid #dde3ec; background: #fff; border-radius: 999px; padding: 4px 12px;
  font-size: 13px; color: #45526a; cursor: pointer; }
.tab em { font-style: normal; margin-left: 6px; color: #2f5fd0; font-weight: 600; }
.tab.on { background: #2f5fd0; border-color: #2f5fd0; color: #fff; }
.tab.on em { color: #fff; }
.head-right { display: flex; align-items: center; gap: 8px; }
.results-head { padding: 11px 16px 8px; }
.results-title { display: flex; align-items: baseline; gap: 10px; }
.datahub-head { align-items: flex-start; gap: 14px; padding: 12px 16px; }
.datahub-head-main { min-width: 0; }
.datahub-title-row { display: flex; align-items: center; gap: 8px; }
.datahub-title-row .cb-card-title { margin: 0; }
.datahub-head .head-right { flex: 0 0 auto; }
.source-summary { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin: 2px 0 10px;
  color: #5a6577; font-size: 12px; }
.compact-source-summary { margin: 5px 0 0; gap: 6px; font-size: 11px; }
.datahub-panel { margin-top: 10px; }
.datahub-offer-expand { padding: 8px 18px; }
.datahub-expand-note { margin: 0 0 8px; }
.datahub-source-link { display: block; margin-top: 4px; color: #2f5fd0; font-size: 11px; }

.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 13px; padding: 0 16px 14px; }
.results-card .cb-card-body { padding: 0 0 14px; }
.card { display: flex; flex-direction: column; min-width: 0; overflow: hidden; border: 1px solid #e5e9f0;
  border-radius: 10px; padding: 0; cursor: pointer; transition: box-shadow .15s, transform .15s; background: #fff; }
.card:hover { box-shadow: 0 6px 18px rgba(30, 60, 120, .10); transform: translateY(-1px); }
.card.excluded { background: #fbfbfc; }
.card-top { display: flex; flex-direction: column; gap: 0; }
.thumb { width: 100%; height: 168px; overflow: hidden; background: #f5f7fb;
  display: flex; align-items: center; justify-content: center; flex: 0 0 auto; }
.thumb :deep(img) { width: 100%; height: 100%; object-fit: contain; }
.thumb :deep(.file-placeholder) { width: 100%; height: 100%; min-height: 0; font-size: 11px; color: #9aa4b5; }
.thumb-txt { font-size: 32px; font-weight: 600; color: #a9b8d0; }
.meta { min-width: 0; padding: 9px 12px 0; }
.title { font-weight: 650; font-size: 13px; color: #1e2a3d; line-height: 1.4;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.sub { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 3px;
  font-size: 11px; color: #7b8697; }
.asin { font-family: ui-monospace, Menlo, monospace; color: #4a5568; }
.dot { color: #cfd6e2; }
.price { color: #c2410c; font-weight: 600; }
.bought { color: #4b7bec; }
.rank { color: #9aa4b5; }
.badges { display: flex; flex-wrap: wrap; gap: 5px; margin: 8px 12px 0; }
.badges :deep(.el-tag) { max-width: 100%; }
.why { margin: 8px 12px 0; font-size: 11px; line-height: 1.5; color: #5a6577; background: #f7f9fc;
  border-left: 3px solid #dbe3f0; padding: 5px 8px; border-radius: 0 6px 6px 0; }
.why b { color: #2f5fd0; font-weight: 600; }
.why.exclude { border-left-color: #cbd3df; }
.why.ai { border-left-color: #b9c9ea; }
.card-foot { display: flex; align-items: center; gap: 12px; margin: auto 12px 0; padding: 8px 0;
  border-top: 1px dashed #e8ecf3; font-size: 11px; color: #8a94a6; }
.kv i { font-style: normal; color: #b3bccb; margin-right: 4px; }
.open-link { margin-left: auto; color: #2f5fd0; }
.pager { display: flex; justify-content: flex-end; margin: 0 16px; }
@media (max-width: 760px) {
  .datahub-head { flex-direction: column; }
  .datahub-head .head-right { width: 100%; justify-content: flex-end; flex-wrap: wrap; }
  .grid { grid-template-columns: 1fr; padding-right: 12px; padding-left: 12px; }
}

.detail { padding: 2px 4px 20px; }
.detail-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.detail-head h3 { font-size: 17px; margin: 0 0 4px; }
.detail-head .sub { font-size: 12px; color: #7b8697; }
.detail-actions { display: flex; align-items: center; gap: 8px; }
.head-desc { margin: 10px 0; }
.detail-tabs { margin-top: 6px; }
.pane-head { display: flex; justify-content: space-between; align-items: center; gap: 10px;
  margin-bottom: 8px; }
.sec { font-size: 13px; margin: 16px 0 8px; color: #22314a; }
.muted { color: #8a94a6; font-size: 12px; }
.warn-text { color: #b45309; }
.good { color: #1f9d55; font-weight: 600; }
.bad { color: #d64545; font-weight: 600; }

.snap-chart { display: flex; align-items: flex-end; gap: 3px; height: 60px; margin-bottom: 8px; }
.snap-bar { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: flex-end;
  font-size: 9px; color: #9aa4b5; }
.snap-bar i { display: block; width: 70%; background: #9db8ef; border-radius: 2px 2px 0 0; }
.snap-bar.bad i { background: #f0c2a8; }

.cost-card { border: 1px solid #e5e9f0; border-radius: 10px; padding: 10px 12px; }
.cost-summary { display: flex; gap: 26px; align-items: baseline; flex-wrap: wrap; }
.cost-summary .k { font-size: 11px; color: #8a94a6; margin-right: 6px; }
.cost-summary b { font-size: 15px; }
.rule-note { margin-top: 8px; font-size: 11px; color: #8a94a6; }
.decide-bar { display: flex; justify-content: space-between; align-items: center; gap: 10px;
  margin: 14px 0 6px; padding: 8px 10px; background: #f7f9fc; border-radius: 8px; flex-wrap: wrap; }
.ctx { font-size: 11px; color: #8a94a6; margin-top: 2px; }
.decide-btn { font-weight: 600; }
.opt-tail { float: right; margin-left: 12px; color: #8a94a6; font-size: 11px; }
.screening-meta { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; color: #5a6577; font-size: 12px; }
.screening-expand { padding: 8px 18px; color: #45526a; font-size: 12px; line-height: 1.6; }
.screening-expand ul { margin: 6px 0 8px; padding-left: 18px; }
.screening-5d-grid { display: grid; grid-template-columns: repeat(5, minmax(150px, 1fr)); gap: 8px; margin: 8px 0 14px; }
.screening-5d-grid section { min-width: 0; padding: 8px; border: 1px solid #e8ecf3; border-radius: 7px; background: #fff; }
.screening-5d-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 5px; }
.screening-detail-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin-top: 10px; }
.screening-detail-grid section { min-width: 0; padding: 8px; border: 1px solid #e8ecf3; border-radius: 7px; background: #fff; }
.screening-evidence-row { margin-top: 5px; padding-top: 5px; border-top: 1px dashed #edf0f5; }
.screening-evidence-row a { margin-left: 6px; color: #2f5fd0; }
.screening-foot { margin-top: 12px; color: #6b7789; font-size: 11px; line-height: 1.6; }
@media (max-width: 1080px) { .screening-5d-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 760px) { .screening-5d-grid, .screening-detail-grid { grid-template-columns: 1fr; } }
.agent-runs-link { display: inline-flex; align-items: center; margin-left: 10px; color: #2f5fd0; font-size: 13px; }
</style>
