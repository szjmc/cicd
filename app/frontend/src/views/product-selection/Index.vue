<template>
  <div class="cb-page selection-page">
    <PageHeader
      title="选品分析与测款"
      description="浏览候选商品图集样式、经营指标与策略初筛结果。收入与测款结论来自已录入事实和人工决策；缺失项保持未知。"
    >
      <template #actions>
        <el-button size="small" @click="goImport">批量导入数据</el-button>
        <el-button size="small" @click="router.push('/product-selection/research')">研究档案</el-button>
        <el-button v-permission="buttonPermissionCode('/product-selection', 'manage-research')"
          size="small" type="primary" plain @click="createVisible = true">新建研究档案</el-button>
        <el-button size="small" type="primary" @click="strategyDialog = true">运行策略筛选</el-button>
      </template>
    </PageHeader>

    <el-alert v-if="demoProfileCount" type="warning" :closable="false" show-icon class="demo-alert"
      title="看板含模拟或测试来源口径。模拟/测试记录只用于演示流程，不作为真实测款依据。" />

    <section class="summary-grid" aria-label="选品概览">
      <article class="summary-card">
        <div class="summary-icon blue">◇</div>
        <div class="summary-copy"><span>研究商品档案</span><b>{{ profiles.length }}</b><small>含图集与商品研究事实</small></div>
      </article>
      <article class="summary-card">
        <div class="summary-icon green">✓</div>
        <div class="summary-copy"><span>满足测款门槛</span><b>{{ testableCount }}</b><small>已由运营记录 PRODUCE 决策</small></div>
      </article>
      <article class="summary-card">
        <div class="summary-icon amber">▦</div>
        <div class="summary-copy"><span>费用完整档案</span><b>{{ costCompleteCount }} <i>/ {{ profiles.length }}</i></b><small>以最近一次五维分析成本状态为准</small></div>
      </article>
      <article class="summary-card">
        <div class="summary-icon violet">▤</div>
        <div class="summary-copy"><span>已登记数据源</span><b>{{ sourceCount }}</b><small>档案来源记录总数</small></div>
      </article>
    </section>

    <nav class="section-nav" aria-label="选品功能">
      <div class="section-tabs" role="tablist">
        <button v-for="tab in sectionTabs" :key="tab.key" type="button" role="tab"
          :aria-selected="activeView === tab.key" class="section-tab"
          :class="{ active: activeView === tab.key }" @click="setView(tab.key)">
          <span>{{ tab.label }}</span><em v-if="tab.key === 'candidates'">{{ profiles.length }}</em>
          <em v-else-if="tab.key === 'ranking'">{{ scoredCount }}</em>
          <em v-else-if="tab.key === 'sources'">{{ sourceCount }}</em>
        </button>
      </div>
      <div v-if="activeView === 'candidates'" class="view-switch" role="group" aria-label="商品视图">
        <button type="button" :class="{ on: viewMode === 'cards' }" @click="viewMode = 'cards'">▦ 图文卡片</button>
        <button type="button" :class="{ on: viewMode === 'table' }" @click="viewMode = 'table'">☷ 数据列表</button>
      </div>
    </nav>

    <template v-if="activeView === 'candidates'">
      <section class="condition-card">
        <div class="condition-title">
          <b>选品条件</b>
          <span class="market-hint">{{ marketSummary }}</span>
        </div>
        <div class="condition-grid">
          <label class="condition-field">
            <span>数据来源口径</span>
            <el-select v-model="filters.source" size="small" clearable placeholder="全部来源">
              <el-option v-for="source in sourceOptions" :key="source" :label="sourceLabel(source)" :value="source" />
            </el-select>
          </label>
          <label class="condition-field">
            <span>费用完整状态</span>
            <el-select v-model="filters.cost" size="small" clearable placeholder="全部状态">
              <el-option label="费用完整" value="COMPLETE" />
              <el-option label="存在费用缺项" value="INCOMPLETE" />
              <el-option label="尚未测算" value="UNANALYZED" />
            </el-select>
          </label>
          <label class="condition-field keyword-field">
            <span>商品名称 / SKU 搜索</span>
            <el-input v-model="filters.keyword" size="small" clearable placeholder="输入商品名或 SKU 关键词筛选"
              @keyup.enter="applyKeyword" />
          </label>
          <div class="condition-actions">
            <el-button size="small" @click="resetFilters">重置条件</el-button>
            <el-button size="small" type="primary" @click="applyKeyword">⌕ 策略初筛</el-button>
          </div>
        </div>
      </section>

      <nav class="bucket-nav" aria-label="候选商品状态分组">
        <div class="bucket-tabs">
          <button v-for="group in groups" :key="group.key" type="button"
            :class="{ active: activeGroup === group.key }" @click="activeGroup = group.key">
            {{ group.label }} <em>{{ groupCount(group.key) }}</em>
          </button>
        </div>
        <span class="display-count">当前显示 {{ visibleProfiles.length }} 条商品档案</span>
      </nav>

      <section v-if="viewMode === 'cards'" class="product-grid" v-loading="loading">
        <article v-for="profile in visibleProfiles" :key="profile.id" class="product-card">
          <div class="product-cover" @click="openArchive(profile)">
            <img v-if="coverFor(profile) && !brokenImages[profile.id]" :src="coverFor(profile)"
              :alt="profile.name" loading="lazy" referrerpolicy="no-referrer"
              @error="markImageBroken(profile.id)" />
            <div v-else class="cover-placeholder">
              <span class="placeholder-glyph">▧</span>
              <span>{{ profile.category || '商品图片待补充' }}</span>
            </div>
            <div class="cover-tags">
              <el-tag size="small" effect="plain" :type="sourceType(profile)" class="source-chip">{{ sourceLabel(profile.data_source) }}</el-tag>
              <span class="market-chip">{{ profile.target_platform || '商品' }} · {{ profile.target_market || '市场未设' }}</span>
            </div>
            <span class="cover-index">RESEARCH / {{ String(profile.id).padStart(2, '0') }}</span>
            <button type="button" class="cover-media" @click.stop="openMedia(profile)">▶ 图集与视频</button>
          </div>
          <div class="product-content">
            <div class="product-heading">
              <div class="product-name" :title="profile.name">{{ profile.name }}</div>
              <el-tag size="small" effect="plain" :type="statusType(profile.status)">{{ statusLabel(profile.status) }}</el-tag>
            </div>
            <div class="sku-row"><span>{{ profile.sku || 'SKU 未配置' }}</span><i>·</i><span>{{ profile.category || '类目未设置' }}</span></div>

            <div class="product-metrics">
              <div class="product-metric">
                <span>周度净收入</span>
                <b>{{ latestRevenue(profile) }}</b>
                <small>{{ profile.latest_week_start ? `截至 ${profile.latest_week_start}` : '尚无周度事实' }}</small>
              </div>
              <div class="product-metric">
                <span>经营利润率</span>
                <el-tooltip content="仅显示最近一次五维分析中、基于完整动态成本模型得出的测算经营利润率；不是已实现利润。" placement="top">
                  <b :class="margin(profile) == null ? 'unknown' : 'profit-value'">{{ marginLabel(profile) }}</b>
                </el-tooltip>
                <small>{{ latestResult(profile) ? '成本模型测算' : '待运行五维分析' }}</small>
              </div>
              <div class="product-metric qualification">
                <span>测款资格</span>
                <el-tag size="small" :type="qualification(profile).type" effect="light">{{ qualification(profile).label }}</el-tag>
                <small>{{ qualificationHint(profile) }}</small>
              </div>
            </div>

            <div class="gap-note" :class="{ clear: !gaps(profile).length }">
              <span class="gap-icon">{{ gaps(profile).length ? 'ⓘ' : '✓' }}</span>
              <span v-if="gaps(profile).length">{{ gaps(profile).join('；') }}</span>
              <span v-else>当前可进入人工测款评审；最终决策仍由运营记录。</span>
            </div>
            <div class="product-actions">
              <el-button size="small" plain @click="openMedia(profile)">▧ 图集与事实</el-button>
              <el-button size="small" type="primary" @click="openArchive(profile)">审核与测款</el-button>
            </div>
          </div>
        </article>
        <el-empty v-if="!visibleProfiles.length && !loading" description="当前筛选下没有商品档案">
          <template #default><el-button size="small" @click="resetFilters">清空筛选</el-button></template>
        </el-empty>
      </section>

      <section v-else class="list-card" v-loading="loading">
        <el-table :data="visibleProfiles" stripe row-key="id" @row-click="openArchive">
          <el-table-column label="商品" min-width="270">
            <template #default="{ row }">
              <div class="list-product">
                <img v-if="coverFor(row) && !brokenImages[row.id]" :src="coverFor(row)" :alt="row.name"
                  loading="lazy" referrerpolicy="no-referrer" @error="markImageBroken(row.id)" />
                <div v-else class="list-thumb-empty">▧</div>
                <div><b>{{ row.name }}</b><small>{{ row.sku || 'SKU 未配置' }} · {{ row.category || '类目未知' }}</small></div>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="来源" width="120"><template #default="{ row }"><el-tag size="small" :type="sourceType(row)">{{ sourceLabel(row.data_source) }}</el-tag></template></el-table-column>
          <el-table-column label="研究状态" width="110"><template #default="{ row }">{{ statusLabel(row.status) }}</template></el-table-column>
          <el-table-column label="周度净收入" width="150"><template #default="{ row }">{{ latestRevenue(row) }}</template></el-table-column>
          <el-table-column label="经营利润率" width="135"><template #default="{ row }">{{ marginLabel(row) }}</template></el-table-column>
          <el-table-column label="测款资格" width="150"><template #default="{ row }"><el-tag size="small" :type="qualification(row).type">{{ qualification(row).label }}</el-tag></template></el-table-column>
          <el-table-column label="数据缺项" min-width="230"><template #default="{ row }">{{ gaps(row).join('；') || '—' }}</template></el-table-column>
          <el-table-column label="操作" width="210" fixed="right">
            <template #default="{ row }">
              <el-button link size="small" @click.stop="openMedia(row)">图集与视频</el-button>
              <el-button link size="small" type="primary" @click.stop="openArchive(row)">审核与测款</el-button>
            </template>
          </el-table-column>
        </el-table>
      </section>
    </template>

    <section v-else-if="activeView === 'ranking'" class="panel-card">
      <div class="panel-heading">
        <div><h2>策略初筛排名</h2><p>按最近一次已保存的综合评分排序；不重新抓取数据，也不替代人工测款结论。</p></div>
        <div class="panel-heading-actions">
          <el-tag type="info" effect="plain">命中 {{ rankedProfiles.length }} 个</el-tag>
          <el-button size="small" @click="strategyDialog = true">调整策略条件</el-button>
        </div>
      </div>
      <el-table v-if="rankedProfiles.length" :data="rankedProfiles" stripe row-key="id">
        <el-table-column type="index" label="排名" width="65" />
        <el-table-column label="商品档案" min-width="250"><template #default="{ row }"><b>{{ row.name }}</b><div class="table-sub">{{ row.sku || 'SKU 未配置' }} · {{ row.category || '类目未设置' }}</div></template></el-table-column>
        <el-table-column label="综合分" width="100" sortable><template #default="{ row }"><b class="score-text">{{ score(row) }}</b></template></el-table-column>
        <el-table-column label="当前策略建议" width="150"><template #default="{ row }"><el-tag size="small" :type="recommendationType(latestResult(row)?.recommendation)">{{ recommendationLabel(latestResult(row)?.recommendation) }}</el-tag></template></el-table-column>
        <el-table-column label="费用状态" width="140"><template #default="{ row }"><el-tag size="small" :type="costStatus(row).type">{{ costStatus(row).label }}</el-tag></template></el-table-column>
        <el-table-column label="来源口径" width="130"><template #default="{ row }">{{ sourceLabel(row.data_source) }}</template></el-table-column>
        <el-table-column label="测款资格" width="150"><template #default="{ row }"><el-tag size="small" :type="qualification(row).type">{{ qualification(row).label }}</el-tag></template></el-table-column>
        <el-table-column label="操作" width="130"><template #default="{ row }"><el-button link type="primary" size="small" @click="openArchive(row)">五维档案</el-button></template></el-table-column>
      </el-table>
      <el-empty v-else description="暂无可排名的已保存评分">
        <template #default><el-button size="small" type="primary" @click="router.push('/product-selection/research')">去研究档案运行五维分析</el-button></template>
      </el-empty>
    </section>

    <section v-else-if="activeView === 'import'" class="panel-card import-panel">
      <div class="panel-heading">
        <div><h2>批量导入周度事实</h2><p>CSV / XLSX；按档案和周起始日去重覆盖。未知成本、退款、费用不会被按 0 补齐。</p></div>
        <el-button size="small" @click="downloadTemplate">下载导入模板</el-button>
      </div>
      <el-alert type="info" :closable="false" show-icon class="import-hint"
        title="导入目标是研究档案的周度事实，不是商品图片或实时采集。请先选择档案、数据来源类型，再进行预检。" />
      <div class="import-controls">
        <label class="condition-field"><span>目标档案</span>
          <el-select v-model="importForm.profileId" size="small" filterable placeholder="选择档案">
            <el-option v-for="profile in profiles" :key="profile.id" :label="`${profile.name}${profile.sku ? ` · ${profile.sku}` : ''}`" :value="profile.id" />
          </el-select>
        </label>
        <label class="condition-field"><span>数据来源类型</span>
          <el-select v-model="importForm.sourceType" size="small">
            <el-option v-for="source in importSourceTypes" :key="source" :label="sourceLabel(source)" :value="source" />
          </el-select>
        </label>
        <label class="condition-field file-field"><span>选择数据文件（.csv / .xlsx）</span>
          <input ref="fileInput" type="file" accept=".csv,.xlsx,.xls" @change="onImportFile" />
          <small v-if="importFile">已选：{{ importFile.name }}</small>
        </label>
        <div class="import-actions">
          <el-button size="small" :loading="importBusy === 'preview'" :disabled="!canImport" @click="previewImport">预检</el-button>
          <el-button v-permission="buttonPermissionCode('/product-selection', 'manage-research')"
            size="small" type="primary" :loading="importBusy === 'run'" :disabled="!canImport" @click="runImport">执行导入</el-button>
        </div>
      </div>
      <el-alert v-if="importError" type="error" :title="importError" :closable="false" show-icon class="import-hint" />
      <section v-if="importPreview" class="import-result">
        <div class="result-heading"><b>预检结果</b><span>不写入数据库</span></div>
        <div class="import-stats"><span>总行数 <b>{{ importPreview.total_rows }}</b></span><span>有效 <b>{{ importPreview.valid_rows }}</b></span><span>错误 <b>{{ importPreview.error_rows }}</b></span></div>
        <p class="muted-line">{{ importPreview.notice }}</p>
        <el-table :data="importPreview.sample || []" size="small" max-height="230">
          <el-table-column prop="product_key" label="商品键" min-width="140" />
          <el-table-column prop="product_name" label="商品名" min-width="160" />
          <el-table-column prop="week_start" label="周起始日" width="120" />
          <el-table-column prop="net_sales_qty" label="净销量" width="90" />
          <el-table-column prop="net_revenue" label="净收入" width="110" />
          <el-table-column label="毛利"><template #default="{ row }">{{ row.gross_profit ?? '未知' }}</template></el-table-column>
        </el-table>
        <el-table v-if="importPreview.errors?.length" :data="importPreview.errors" size="small" max-height="180" class="error-table">
          <el-table-column prop="row_no" label="行号" width="80" /><el-table-column label="错误"><template #default="{ row }">{{ (row.errors || []).join('；') }}</template></el-table-column>
        </el-table>
      </section>
      <section v-if="importResult" class="import-result">
        <div class="result-heading"><b>最近导入结果</b><el-tag type="success" effect="plain">导入完成</el-tag></div>
        <div class="import-stats"><span>有效行 <b>{{ importResult.imported_rows ?? 0 }}</b></span><span>错误行 <b>{{ importResult.error_rows ?? 0 }}</b></span><span>新建事实 <b>{{ importResult.facts_created ?? 0 }}</b></span><span>覆盖事实 <b>{{ importResult.facts_updated ?? 0 }}</b></span></div>
        <p class="muted-line">{{ importResult.notice }}</p>
      </section>
    </section>

    <section v-else class="panel-card">
      <div class="panel-heading">
        <div><h2>数据来源管理</h2><p>按档案追踪来源类型、引用、置信度和登记时间；数据源记录不会自动视为已核实证据。</p></div>
        <div class="panel-heading-actions">
          <el-select v-model="sourceFilterProfile" size="small" clearable filterable placeholder="全部档案" style="width: 220px">
            <el-option v-for="profile in profiles" :key="profile.id" :label="`${profile.name}${profile.sku ? ` · ${profile.sku}` : ''}`" :value="profile.id" />
          </el-select>
          <el-button v-permission="buttonPermissionCode('/product-selection', 'manage-research')"
            size="small" type="primary" @click="openSourceDialog()">登记数据源</el-button>
          <el-button size="small" :loading="sourcesLoading" @click="loadSources">刷新</el-button>
        </div>
      </div>
      <div class="source-stat-row">
        <span>来源记录 <b>{{ sourceRows.length }}</b></span>
        <span v-for="(count, type) in sourceTypeCounts" :key="type">{{ sourceLabel(String(type)) }} <b>{{ count }}</b></span>
      </div>
      <el-table v-loading="sourcesLoading" :data="sourceRows" stripe row-key="id">
        <el-table-column label="研究档案 / SKU" min-width="220"><template #default="{ row }"><b>{{ row.profile_name }}</b><div class="table-sub">{{ row.profile_sku || 'SKU 未关联' }}</div></template></el-table-column>
        <el-table-column prop="source_name" label="数据源名称" min-width="190" />
        <el-table-column label="来源类型" width="130"><template #default="{ row }"><el-tag size="small" :type="sourceType({ data_source: row.source_type })">{{ sourceLabel(row.source_type) }}</el-tag></template></el-table-column>
        <el-table-column label="引用 / 链接" min-width="220" show-overflow-tooltip><template #default="{ row }"><a v-if="externalHref(row.reference)" :href="externalHref(row.reference) || undefined" target="_blank" rel="noopener noreferrer">{{ row.reference }}</a><span v-else>{{ row.reference || '未提供' }}</span></template></el-table-column>
        <el-table-column label="置信度" width="100"><template #default="{ row }">{{ row.confidence == null ? '未填写' : `${Math.round(row.confidence * 100)}%` }}</template></el-table-column>
        <el-table-column label="登记时间" width="165"><template #default="{ row }">{{ formatDate(row.fetched_at || row.created_at) }}</template></el-table-column>
        <el-table-column label="操作" width="120"><template #default="{ row }"><el-button link type="primary" size="small" @click="openArchive(profiles.find((p) => p.id === row.profile_id))">查看档案</el-button></template></el-table-column>
      </el-table>
      <el-empty v-if="!sourceRows.length && !sourcesLoading" description="当前没有来源记录">
        <template #default><el-button v-if="profiles.length" size="small" type="primary" @click="openSourceDialog()">登记第一个数据源</el-button></template>
      </el-empty>
    </section>

    <el-dialog v-model="strategyDialog" title="运行策略筛选" width="520px">
      <el-alert type="info" :closable="false" show-icon class="dialog-info"
        title="该操作只基于已有研究档案与最新已保存评分排序，不执行实时采集，也不直接生成测款批准决策。" />
      <el-form label-width="135px" size="small">
        <el-form-item label="最低综合分"><el-input-number v-model="strategyDraft.minScore" :min="0" :max="100" :step="5" /></el-form-item>
        <el-form-item label="费用要求"><el-select v-model="strategyDraft.cost"><el-option label="不限制" value="ALL" /><el-option label="仅费用完整" value="COMPLETE" /></el-select></el-form-item>
        <el-form-item label="来源口径"><el-select v-model="strategyDraft.source" clearable placeholder="全部来源"><el-option v-for="source in sourceOptions" :key="source" :label="sourceLabel(source)" :value="source" /></el-select></el-form-item>
        <el-form-item label="模拟 / 测试数据"><el-switch v-model="strategyDraft.excludeTest" active-text="排除" inactive-text="允许查看" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="strategyDialog = false">取消</el-button><el-button type="primary" @click="runStrategy">运行筛选</el-button></template>
    </el-dialog>

    <el-dialog v-model="createVisible" title="新建研究档案" width="560px">
      <el-form label-position="top" size="small">
        <div class="form-two-col">
          <el-form-item label="商品名称"><el-input v-model="profileDraft.name" /></el-form-item>
          <el-form-item label="SKU（可选）"><el-input v-model="profileDraft.sku" placeholder="录入现有 SKU 或候选 SKU 标识" /></el-form-item>
          <el-form-item label="类目"><el-input v-model="profileDraft.category" /></el-form-item>
          <el-form-item label="目标平台"><el-input v-model="profileDraft.target_platform" placeholder="Amazon / Shopee / TikTok" /></el-form-item>
          <el-form-item label="目标市场"><el-input v-model="profileDraft.target_market" placeholder="US / SG / JP" /></el-form-item>
          <el-form-item label="数据来源口径"><el-select v-model="profileDraft.data_source" style="width:100%"><el-option v-for="source in importSourceTypes" :key="source" :label="sourceLabel(source)" :value="source" /></el-select></el-form-item>
        </div>
        <el-form-item label="主图链接（可选）"><el-input v-model="profileDraft.main_image_url" placeholder="https://…" /></el-form-item>
        <el-alert type="warning" :closable="false" title="新档案默认来源为 MOCK（模拟）。若选择 INTERNAL，请确保后续录入数据确为内部可核实事实。" />
      </el-form>
      <template #footer><el-button @click="createVisible = false">取消</el-button><el-button v-permission="buttonPermissionCode('/product-selection', 'manage-research')" type="primary" :loading="creating" @click="createProfile">创建档案</el-button></template>
    </el-dialog>

    <el-dialog v-model="mediaDialog" :title="mediaProfile ? `${mediaProfile.name} · 图集与视频` : '图集与视频'" width="850px" top="6vh">
      <div v-if="mediaProfile" class="media-dialog">
        <div class="media-preview-grid">
          <div v-for="(url, index) in mediaImages(mediaProfile)" :key="`${url}-${index}`" class="media-preview">
            <img :src="safeMediaUrl(url) || undefined" :alt="`${mediaProfile.name} 图片 ${index + 1}`" loading="lazy" referrerpolicy="no-referrer" />
            <span>{{ index === 0 ? '主图' : `图片 ${index + 1}` }}</span>
          </div>
          <el-empty v-if="!mediaImages(mediaProfile).length" :image-size="72" description="还没有商品图片" />
        </div>
        <div v-if="mediaVideos(mediaProfile).length" class="video-list">
          <b>视频</b>
          <div v-for="(url, index) in mediaVideos(mediaProfile)" :key="`${url}-${index}`" class="video-item">
            <video v-if="isPlayableVideo(url)" :src="safeMediaUrl(url) || undefined" controls preload="metadata" />
            <a v-else :href="safeMediaUrl(url) || undefined" target="_blank" rel="noopener noreferrer">▶ 打开视频 {{ index + 1 }}</a>
          </div>
        </div>
        <el-divider />
        <div class="media-editor-title"><b>商品资料</b><span>只保存链接与 SKU 标识，不上传文件</span></div>
        <el-form label-position="top" size="small">
          <div class="form-two-col">
            <el-form-item label="SKU"><el-input v-model="mediaDraft.sku" :disabled="!canManage" /></el-form-item>
            <el-form-item label="主图 URL"><el-input v-model="mediaDraft.mainImage" :disabled="!canManage" placeholder="https://…" /></el-form-item>
          </div>
          <el-form-item label="图集图片 URL（每行一个）"><el-input v-model="mediaDraft.images" type="textarea" :rows="3" :disabled="!canManage" placeholder="https://…" /></el-form-item>
          <el-form-item label="视频 URL（每行一个）"><el-input v-model="mediaDraft.videos" type="textarea" :rows="2" :disabled="!canManage" placeholder="MP4/WebM 直链或可访问的分享链接" /></el-form-item>
        </el-form>
      </div>
      <template #footer>
        <el-button @click="mediaDialog = false">关闭</el-button>
        <el-button v-if="canManage" type="primary" :loading="savingMedia" @click="saveMedia">保存商品资料</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="sourceDialog" title="登记研究数据源" width="540px">
      <el-form label-position="top" size="small">
        <el-form-item label="目标档案"><el-select v-model="sourceDraft.profileId" filterable style="width:100%"><el-option v-for="profile in profiles" :key="profile.id" :label="`${profile.name}${profile.sku ? ` · ${profile.sku}` : ''}`" :value="profile.id" /></el-select></el-form-item>
        <el-form-item label="来源名称"><el-input v-model="sourceDraft.name" /></el-form-item>
        <div class="form-two-col">
          <el-form-item label="来源类型"><el-select v-model="sourceDraft.type" style="width:100%"><el-option v-for="source in importSourceTypes" :key="source" :label="sourceLabel(source)" :value="source" /></el-select></el-form-item>
          <el-form-item label="置信度（可选）"><el-input-number v-model="sourceDraft.confidence" :min="0" :max="1" :step="0.05" style="width:100%" /></el-form-item>
        </div>
        <el-form-item label="引用 / 链接"><el-input v-model="sourceDraft.reference" placeholder="网页、报告编号或文件引用" /></el-form-item>
        <el-form-item label="证据维度"><el-select v-model="sourceDraft.dimension" clearable style="width:100%"><el-option label="市场需求" value="market_demand" /><el-option label="竞争格局" value="competition" /><el-option label="供应商 / 报价" value="supplier" /><el-option label="动态成本" value="dynamic_cost" /><el-option label="商品风险" value="product_risk" /></el-select></el-form-item>
        <el-form-item label="结构化证据 JSON（可选）"><el-input v-model="sourceDraft.payload" type="textarea" :rows="4" placeholder="输入 JSON 对象；未知字段留空，不填 0" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="sourceDialog = false">取消</el-button><el-button v-permission="buttonPermissionCode('/product-selection', 'manage-research')" type="primary" :loading="sourceSaving" @click="saveSource">保存来源</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import { fileDownload, selectionApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { buttonPermissionCode } from '@/router/menu'

const router = useRouter()
const auth = useAuthStore()
const loading = ref(false)
const profiles = ref<any[]>([])
const resultByProfile = ref<Record<number, any>>({})
const activeView = ref('candidates')
const activeGroup = ref('candidate')
const viewMode = ref<'cards' | 'table'>('cards')
const filters = reactive({ source: '', cost: '', keyword: '' })
const appliedFilters = ref({ source: '', cost: '', keyword: '' })
const brokenImages = ref<Record<number, boolean>>({})
const sourcesLoading = ref(false)
const sourceRows = ref<any[]>([])
const sourceFilterProfile = ref<number | undefined>()
const strategyDialog = ref(false)
const strategyDraft = reactive({ minScore: 0, cost: 'ALL', source: '', excludeTest: true })
const strategyRules = ref({ minScore: 0, cost: 'ALL', source: '', excludeTest: true })
const createVisible = ref(false)
const creating = ref(false)
const mediaDialog = ref(false)
const mediaProfile = ref<any>(null)
const savingMedia = ref(false)
const sourceDialog = ref(false)
const sourceSaving = ref(false)
const importBusy = ref('')
const importError = ref('')
const importPreview = ref<any>(null)
const importResult = ref<any>(null)
const importFile = ref<File | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)
const importForm = reactive<{ profileId: number | undefined; sourceType: string }>({ profileId: undefined, sourceType: 'INTERNAL' })
const importSourceTypes = ['INTERNAL', 'PAID_EXTERNAL', 'OPEN_PUBLIC', 'MOCK', 'TEST']
const profileDraft = reactive({ name: '', sku: '', category: '', target_platform: 'Amazon', target_market: 'US', data_source: 'MOCK', main_image_url: '' })
const mediaDraft = reactive({ sku: '', mainImage: '', images: '', videos: '' })
const sourceDraft = reactive({ profileId: undefined as number | undefined, name: '', type: 'INTERNAL', confidence: undefined as number | undefined, reference: '', dimension: '', payload: '' })
const canManage = computed(() => auth.has('selection:manage') && auth.has(buttonPermissionCode('/product-selection', 'manage-research')))
const canImport = computed(() => !!importForm.profileId && !!importFile.value && importBusy.value === '')
const sourceOptions = computed(() => [...new Set(profiles.value.map((p) => String(p.data_source || 'UNKNOWN').toUpperCase()))].sort())
const sectionTabs = [
  { key: 'candidates', label: '候选商品画廊' },
  { key: 'ranking', label: '策略初筛排名' },
  { key: 'import', label: '批量导入' },
  { key: 'sources', label: '数据源管理' },
]
const groups = [
  { key: 'candidate', label: '候选与待确认' },
  { key: 'testable', label: '可测款' },
  { key: 'verify', label: '需人工核实' },
]
const scoredCount = computed(() => Object.keys(resultByProfile.value).length)
const sourceCount = computed(() => profiles.value.reduce((total, p) => total + Number(p.source_count || 0), 0))
const costCompleteCount = computed(() => profiles.value.filter((p) => latestResult(p) && latestResult(p).has_unknown_cost === false).length)
const demoProfileCount = computed(() => profiles.value.filter((p) => hasTestData(p)).length)
const marketSummary = computed(() => {
  const markets = [...new Set(profiles.value.map((p) => p.target_market).filter(Boolean))]
  const categories = [...new Set(profiles.value.map((p) => p.category).filter(Boolean))]
  if (!profiles.value.length) return '尚无研究档案'
  return `${markets.length === 1 ? markets[0] : markets.length ? `${markets.length} 个市场` : '市场未设'} · ${categories.length === 1 ? categories[0] : categories.length ? '多类目' : '全类目'}`
})
const filteredProfiles = computed(() => {
  const applied = appliedFilters.value
  return profiles.value.filter((p) => {
    if (applied.source && String(p.data_source || '').toUpperCase() !== applied.source) return false
    const c = costStatus(p).key
    if (applied.cost && c !== applied.cost) return false
    if (applied.keyword) {
      const keyword = applied.keyword.trim().toLowerCase()
      if (!`${p.name || ''} ${p.sku || ''} ${p.category || ''}`.toLowerCase().includes(keyword)) return false
    }
    return true
  })
})
const visibleProfiles = computed(() => filteredProfiles.value.filter((p) => groupFor(p) === activeGroup.value))
const rankedProfiles = computed(() => filteredProfiles.value
  .filter((p) => latestResult(p))
  .filter((p) => Number(latestResult(p)?.total_score ?? 0) >= Number(strategyRules.value.minScore || 0))
  .filter((p) => strategyRules.value.cost !== 'COMPLETE' || costStatus(p).key === 'COMPLETE')
  .filter((p) => !strategyRules.value.source || String(p.data_source || '').toUpperCase() === strategyRules.value.source)
  .filter((p) => !strategyRules.value.excludeTest || !hasTestData(p))
  .sort((a, b) => Number(latestResult(b)?.total_score || 0) - Number(latestResult(a)?.total_score || 0)))
const testableCount = computed(() => profiles.value.filter((p) => hasApprovedTestDecision(p)).length)
const sourceTypeCounts = computed(() => sourceRows.value.reduce((counts: Record<string, number>, row) => {
  const key = String(row.source_type || 'UNKNOWN').toUpperCase()
  counts[key] = (counts[key] || 0) + 1
  return counts
}, {}))

function latestResult(profile: any) { return resultByProfile.value[Number(profile?.id)] || null }
function score(profile: any) { return Number(latestResult(profile)?.total_score ?? 0).toFixed(1) }
function costStatus(profile: any) {
  const result = latestResult(profile)
  if (!result) return { key: 'UNANALYZED', label: '尚未测算', type: 'info' }
  if (result.has_unknown_cost) return { key: 'INCOMPLETE', label: '存在费用缺项', type: 'warning' }
  return { key: 'COMPLETE', label: '费用完整', type: 'success' }
}
function hasTestData(profile: any) {
  if (profile?.contains_test_data) return true
  const sources = [profile?.data_source, profile?.latest_week_data_source,
    ...(profile?.source_types || []), ...(profile?.weekly_fact_source_types || [])]
  return sources.some((x) => ['MOCK', 'TEST', 'SIMULATED'].includes(String(x || '').toUpperCase()))
}
function gaps(profile: any): string[] {
  const result = latestResult(profile)
  const missing: string[] = []
  if (!Number(profile.weekly_fact_count || 0)) missing.push('缺少周度经营事实')
  if (!Number(profile.source_count || 0)) missing.push('未登记数据来源')
  if (!result) missing.push('尚未运行五维分析')
  else if (result.has_unknown_cost) missing.push('动态成本模型存在缺项（详细字段见五维档案）')
  if (result?.recommendation === 'REVIEW') missing.push('分析闸门要求人工复核')
  if (hasTestData(profile)) missing.push('含模拟/测试来源，不可作为真实测款结论')
  return missing
}
function hasApprovedTestDecision(profile: any) {
  return profile.latest_test_decision === 'PRODUCE' && gaps(profile).length === 0
}
function groupFor(profile: any) {
  if (hasApprovedTestDecision(profile)) return 'testable'
  return gaps(profile).length ? 'verify' : 'candidate'
}
function groupCount(group: string) { return filteredProfiles.value.filter((p) => groupFor(p) === group).length }
function qualification(profile: any) {
  const decision = profile.latest_test_decision
  if (decision === 'PRODUCE' && hasApprovedTestDecision(profile)) return { label: '可测款 · 已批准', type: 'success' }
  if (decision === 'PRODUCE') return { label: '已有批准 · 待复核', type: 'warning' }
  if (decision === 'SUPPLEMENT') return { label: '待补充后复核', type: 'warning' }
  if (decision === 'DELIST') return { label: '已放弃', type: 'info' }
  if (gaps(profile).length) return { label: '需人工核实', type: 'warning' }
  if (profile.latest_review_decision === 'APPROVE') return { label: '待记录测款决策', type: 'success' }
  return { label: '待人工评审', type: 'info' }
}
function qualificationHint(profile: any) {
  if (profile.latest_test_decision === 'PRODUCE' && hasApprovedTestDecision(profile)) return '人工已记录测款批准'
  if (profile.latest_test_decision === 'PRODUCE') return '现有批准记录遇到当前缺项，需复核'
  if (profile.latest_test_decision === 'SUPPLEMENT') return '已有补充资料决策'
  if (profile.latest_test_decision === 'DELIST') return '人工已记录放弃'
  if (gaps(profile).length) return '请先补齐数据 / 费用缺项'
  return '请在研究档案完成审核流程'
}
function margin(profile: any): number | null {
  const result = latestResult(profile)
  if (!result || result.has_unknown_cost || result.estimated_cost == null || result.estimated_profit == null) return null
  const estimatedRevenue = Number(result.estimated_cost) + Number(result.estimated_profit)
  if (!Number.isFinite(estimatedRevenue) || estimatedRevenue <= 0) return null
  return Number(result.estimated_profit) / estimatedRevenue
}
function marginLabel(profile: any) { const value = margin(profile); return value == null ? '未知' : `${(value * 100).toFixed(1)}%` }
function latestRevenue(profile: any) {
  if (profile.latest_week_net_revenue == null) return '未知'
  const amount = Number(profile.latest_week_net_revenue)
  const currency = String(profile.latest_week_currency || '').toUpperCase()
  try { return new Intl.NumberFormat('en', { style: 'currency', currency, maximumFractionDigits: 2 }).format(amount) }
  catch { return `${amount.toFixed(2)} ${currency}`.trim() }
}
function statusLabel(status: string) {
  return ({ RESEARCH: '调研中', DRAFT: '草稿', SCREENED: '已初筛', REVIEWED: '已评审', APPROVED: '已通过', REJECTED: '已驳回', DECIDED: '已决策', ARCHIVED: '已归档' } as any)[status] || status || '未设置'
}
function statusType(status: string) { return status === 'REVIEWED' || status === 'APPROVED' ? 'success' : status === 'REJECTED' || status === 'ARCHIVED' ? 'info' : 'warning' }
function sourceLabel(source: string) {
  return ({ INTERNAL: '内部数据', PAID_EXTERNAL: '付费外部', OPEN_PUBLIC: '公开数据', MOCK: '演示模拟', TEST: '测试数据', UNKNOWN: '来源未知' } as any)[String(source || '').toUpperCase()] || source || '来源未知'
}
function sourceType(profile: any) {
  const source = String(profile?.data_source || '').toUpperCase()
  return source === 'MOCK' || source === 'TEST' ? 'warning' : source === 'INTERNAL' ? 'success' : 'info'
}
function recommendationLabel(value?: string) { return ({ PRODUCE: '建议推进', SUPPLEMENT: '可补充', REVIEW: '需复核', DELIST: '建议放弃' } as any)[value || ''] || value || '未分析' }
function recommendationType(value?: string) { return value === 'PRODUCE' ? 'success' : value === 'DELIST' ? 'danger' : value === 'SUPPLEMENT' ? 'warning' : 'info' }
function coverFor(profile: any) { return safeMediaUrl(profile.main_image_url || profile.image_urls?.[0] || '') }
function safeMediaUrl(value: unknown): string {
  const raw = String(value || '').trim()
  if (!raw) return ''
  if (raw.startsWith('/') && !raw.startsWith('//')) return raw
  try { const parsed = new URL(raw); return ['http:', 'https:'].includes(parsed.protocol) ? parsed.href : '' }
  catch { return '' }
}
function markImageBroken(id: number) { brokenImages.value = { ...brokenImages.value, [id]: true } }
function mediaImages(profile: any): string[] {
  const raw = [profile?.main_image_url, ...(Array.isArray(profile?.image_urls) ? profile.image_urls : [])]
  return [...new Set(raw.map((u) => safeMediaUrl(u)).filter(Boolean))]
}
function mediaVideos(profile: any): string[] { return (Array.isArray(profile?.video_urls) ? profile.video_urls : []).map((u: any) => safeMediaUrl(u)).filter(Boolean) }
function isPlayableVideo(url: string) { return /\.(mp4|webm|m4v|ogg)(?:$|[?#])/i.test(url) }
function formatDate(value?: string) { return value ? String(value).replace('T', ' ').slice(0, 16) : '未登记' }
function externalHref(value: unknown): string {
  const raw = String(value || '').trim()
  if (!raw) return ''
  try { const parsed = new URL(raw); return ['http:', 'https:'].includes(parsed.protocol) ? parsed.href : '' }
  catch { return '' }
}
function applyKeyword() { appliedFilters.value = { ...filters } }
function resetFilters() {
  filters.source = ''; filters.cost = ''; filters.keyword = ''
  appliedFilters.value = { source: '', cost: '', keyword: '' }
}
function setView(key: string) {
  activeView.value = key
  if (key === 'sources') void loadSources()
}
async function loadDashboard() {
  loading.value = true
  try {
    const [profileRows, resultRows] = await Promise.all([selectionApi.profiles(), selectionApi.results()])
    profiles.value = profileRows || []
    const map: Record<number, any> = {}
    ;[...(resultRows || [])].sort((a: any, b: any) => Number(b.id || 0) - Number(a.id || 0))
      .forEach((row: any) => { if (!map[Number(row.profile_id)]) map[Number(row.profile_id)] = row })
    resultByProfile.value = map
    if (!importForm.profileId && profiles.value.length) importForm.profileId = Number(profiles.value[0].id)
  } finally { loading.value = false }
}
async function loadSources() {
  sourcesLoading.value = true
  try { sourceRows.value = await selectionApi.sources(sourceFilterProfile.value) || [] }
  catch (error: any) { ElMessage.error(error?.response?.data?.message || '数据源列表读取失败') }
  finally { sourcesLoading.value = false }
}
function runStrategy() {
  strategyRules.value = { ...strategyDraft }
  strategyDialog.value = false
  activeView.value = 'ranking'
  if (!rankedProfiles.value.length) ElMessage.info('当前条件下没有已保存评分；先到研究档案运行五维分析。')
}
function openArchive(profile?: any) {
  if (!profile?.id) { router.push('/product-selection/research'); return }
  router.push({ path: '/product-selection/research', query: { profile_id: String(profile.id) } })
}
function openMedia(profile: any) {
  mediaProfile.value = profile
  mediaDraft.sku = profile.sku || ''
  mediaDraft.mainImage = profile.main_image_url || ''
  mediaDraft.images = (profile.image_urls || []).join('\n')
  mediaDraft.videos = (profile.video_urls || []).join('\n')
  mediaDialog.value = true
}
function parseLinks(text: string): string[] { return [...new Set(text.split(/\r?\n/).map((x) => x.trim()).filter(Boolean))] }
function validMediaLink(value: string) { return !!safeMediaUrl(value) }
async function saveMedia() {
  if (!mediaProfile.value) return
  const urls = [...parseLinks(mediaDraft.images), ...parseLinks(mediaDraft.videos), mediaDraft.mainImage.trim()].filter(Boolean)
  if (urls.some((url) => !validMediaLink(url))) return ElMessage.warning('图集与视频链接仅支持 http、https 或站内相对路径。')
  const images = parseLinks(mediaDraft.images)
  const mainImage = mediaDraft.mainImage.trim()
  if (mainImage && !images.includes(mainImage)) images.unshift(mainImage)
  savingMedia.value = true
  try {
    const result = await selectionApi.updateProfileMedia(mediaProfile.value.id, {
      sku: mediaDraft.sku.trim() || null, main_image_url: mainImage || null,
      image_urls: images, video_urls: parseLinks(mediaDraft.videos),
    })
    profiles.value = profiles.value.map((p) => p.id === result.id ? { ...p, ...result } : p)
    mediaProfile.value = { ...mediaProfile.value, ...result }
    brokenImages.value = { ...brokenImages.value, [result.id]: false }
    ElMessage.success('商品 SKU / 媒体资料已保存')
  } catch (error: any) { ElMessage.error(error?.response?.data?.message || '保存商品资料失败') }
  finally { savingMedia.value = false }
}
function openSourceDialog(profileId?: number) {
  sourceDraft.profileId = profileId || sourceFilterProfile.value || Number(profiles.value[0]?.id) || undefined
  sourceDraft.name = ''; sourceDraft.type = 'INTERNAL'; sourceDraft.confidence = undefined
  sourceDraft.reference = ''; sourceDraft.dimension = ''; sourceDraft.payload = ''
  sourceDialog.value = true
}
async function saveSource() {
  if (!sourceDraft.profileId) return ElMessage.warning('请选择目标档案')
  if (!sourceDraft.name.trim()) return ElMessage.warning('请填写来源名称')
  let payload: Record<string, any> = {}
  if (sourceDraft.payload.trim()) {
    try {
      const parsed = JSON.parse(sourceDraft.payload)
      if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') throw new Error('证据 JSON 必须是对象')
      payload = parsed
    } catch (error: any) { return ElMessage.warning(error?.message || '证据 JSON 格式错误') }
  }
  if (sourceDraft.dimension) payload.dimension = sourceDraft.dimension
  sourceSaving.value = true
  try {
    await selectionApi.addSource(sourceDraft.profileId, {
      source_name: sourceDraft.name.trim(), source_type: sourceDraft.type,
      reference: sourceDraft.reference.trim() || null,
      confidence: sourceDraft.confidence ?? null, payload,
    })
    sourceDialog.value = false
    ElMessage.success('数据源已登记')
    await loadDashboard()
    if (activeView.value === 'sources') await loadSources()
  } catch (error: any) { ElMessage.error(error?.response?.data?.message || '登记数据源失败') }
  finally { sourceSaving.value = false }
}
function goImport() { setView('import') }
function onImportFile(event: Event) {
  const target = event.target as HTMLInputElement
  importFile.value = target.files?.[0] || null
  importPreview.value = null
  importError.value = ''
}
async function previewImport() {
  if (!canImport.value || !importFile.value || !importForm.profileId) return
  importError.value = ''; importBusy.value = 'preview'
  try { importPreview.value = await selectionApi.previewImport(importForm.profileId, importFile.value) }
  catch (error: any) { importError.value = error?.response?.data?.detail || error?.message || '预检失败' }
  finally { importBusy.value = '' }
}
async function runImport() {
  if (!canImport.value || !importFile.value || !importForm.profileId) return
  importError.value = ''; importBusy.value = 'run'
  try {
    importResult.value = await selectionApi.runImport(importForm.profileId, importFile.value, importForm.sourceType)
    ElMessage.success(`导入完成：写入 ${importResult.value?.imported_rows ?? 0} 行`)
    importPreview.value = null
    await loadDashboard()
  } catch (error: any) { importError.value = error?.response?.data?.detail || error?.message || '导入失败' }
  finally { importBusy.value = '' }
}
async function downloadTemplate() {
  try { await fileDownload('/product-selection/imports/template?format=csv', '选品数据导入模板.csv') }
  catch (error: any) { ElMessage.error(error?.message || '模板下载失败') }
}
async function createProfile() {
  if (!profileDraft.name.trim()) return ElMessage.warning('请填写商品名称')
  if (profileDraft.main_image_url && !validMediaLink(profileDraft.main_image_url.trim())) return ElMessage.warning('主图链接仅支持 http、https 或站内相对路径。')
  creating.value = true
  try {
    const created = await selectionApi.createProfile({ ...profileDraft, name: profileDraft.name.trim(), sku: profileDraft.sku.trim() || null, main_image_url: profileDraft.main_image_url.trim() || null })
    createVisible.value = false
    Object.assign(profileDraft, { name: '', sku: '', category: '', target_platform: 'Amazon', target_market: 'US', data_source: 'MOCK', main_image_url: '' })
    await loadDashboard()
    if (created?.id) openMedia(profiles.value.find((p) => p.id === created.id) || created)
    ElMessage.success('研究档案已创建')
  } catch (error: any) { ElMessage.error(error?.response?.data?.message || '创建档案失败') }
  finally { creating.value = false }
}
watch(sourceFilterProfile, () => { if (activeView.value === 'sources') void loadSources() })
watch(() => importForm.profileId, () => { importPreview.value = null; importResult.value = null })
onMounted(loadDashboard)
</script>

<style scoped>
.selection-page { color: #1d2d48; }
.demo-alert { margin: -4px 0 12px; }
.summary-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 16px; }
.summary-card { min-height: 92px; display: flex; align-items: center; gap: 14px; padding: 14px 17px; background: #fff; border: 1px solid #e4eaf3; border-radius: 13px; box-shadow: 0 2px 6px rgba(30, 58, 106, .035); }
.summary-icon { width: 40px; height: 40px; display: grid; place-items: center; flex: 0 0 auto; border-radius: 12px; font-size: 20px; font-weight: 700; }
.summary-icon.blue { background: #edf4ff; color: #3977e8; }.summary-icon.green { background: #e9fbf2; color: #11a978; }.summary-icon.amber { background: #fff7e6; color: #d89017; }.summary-icon.violet { background: #eef0ff; color: #586ce0; }
.summary-copy { min-width: 0; display: grid; gap: 3px; }.summary-copy span { color: #52617a; font-size: 12px; }.summary-copy b { font-size: 23px; line-height: 1.1; color: #142544; font-variant-numeric: tabular-nums; }.summary-copy b i { color: #78859b; font-size: 14px; font-style: normal; font-weight: 500; }.summary-copy small { color: #8995a8; font-size: 11px; }
.section-nav { min-height: 43px; display: flex; align-items: stretch; justify-content: space-between; gap: 12px; margin-bottom: 16px; border-bottom: 1px solid #e5ebf3; }
.section-tabs { display: flex; align-items: stretch; gap: 20px; overflow-x: auto; }.section-tab { position: relative; display: inline-flex; align-items: center; gap: 8px; padding: 0 3px 10px; border: 0; border-bottom: 2px solid transparent; margin-bottom: -1px; background: transparent; color: #586781; font-size: 13px; cursor: pointer; white-space: nowrap; }.section-tab.active { color: #2f69dc; border-bottom-color: #3476f6; font-weight: 650; }.section-tab em { color: #52617a; font-style: normal; font-size: 11px; }.section-tab.active em { color: #2f69dc; }
.view-switch { align-self: center; display: inline-flex; gap: 3px; padding: 3px; border: 1px solid #e1e8f2; border-radius: 8px; background: #fff; }.view-switch button { border: 0; border-radius: 6px; padding: 5px 9px; background: transparent; color: #687790; font-size: 11.5px; cursor: pointer; white-space: nowrap; }.view-switch button.on { background: #edf3ff; color: #2864d8; font-weight: 650; }
.condition-card { margin-bottom: 15px; padding: 13px 16px 15px; border: 1px solid #e3eaf4; border-radius: 12px; background: #fff; box-shadow: 0 2px 5px rgba(27, 50, 91, .035); }.condition-title { display: flex; justify-content: space-between; gap: 12px; margin-bottom: 11px; color: #203252; font-size: 13px; }.market-hint { padding: 3px 9px; border-radius: 999px; background: #f1f4f8; color: #718099; font-size: 11px; font-weight: 400; }.condition-grid { display: grid; grid-template-columns: minmax(165px, 1fr) minmax(165px, 1fr) minmax(210px, 1fr) auto; gap: 12px; align-items: end; }.condition-field { min-width: 0; display: grid; gap: 5px; }.condition-field > span { color: #687790; font-size: 11.5px; }.condition-field :deep(.el-select), .condition-field :deep(.el-input) { width: 100%; }.condition-actions { display: flex; gap: 7px; white-space: nowrap; }
.bucket-nav { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 4px 0 10px; }.bucket-tabs { display: flex; gap: 16px; overflow-x: auto; }.bucket-tabs button { display: inline-flex; gap: 8px; align-items: center; padding: 8px 3px; border: 0; border-bottom: 2px solid transparent; background: none; color: #596982; cursor: pointer; font-size: 12.5px; white-space: nowrap; }.bucket-tabs button.active { color: #2866df; border-bottom-color: #3476f6; font-weight: 650; }.bucket-tabs em { font-style: normal; font-size: 11px; }.display-count { flex: 0 0 auto; color: #8995a8; font-size: 11.5px; }
.product-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; align-items: stretch; }.product-card { display: flex; flex-direction: column; min-width: 0; overflow: hidden; border: 1px solid #e2e8f1; border-radius: 14px; background: #fff; box-shadow: 0 2px 6px rgba(28, 53, 95, .04); transition: transform .15s, box-shadow .15s; }.product-card:hover { transform: translateY(-2px); box-shadow: 0 8px 22px rgba(34, 64, 116, .1); }.product-cover { position: relative; height: 194px; display: flex; align-items: center; justify-content: center; overflow: hidden; background: linear-gradient(135deg, #e9eef6, #d8e2ee); cursor: pointer; }.product-cover > img { width: 100%; height: 100%; object-fit: contain; background: #f2f5f9; }.cover-placeholder { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 7px; width: 100%; height: 100%; color: #8290a6; background: radial-gradient(circle at 50% 40%, #f8fafc, #e7edf5); font-size: 11px; }.placeholder-glyph { color: #9aaac0; font-size: 44px; line-height: 1; }.cover-tags { position: absolute; top: 10px; left: 10px; right: 10px; display: flex; justify-content: space-between; gap: 8px; }.source-chip { background: rgba(255,255,255,.92); border: 0; }.market-chip { max-width: 55%; overflow: hidden; padding: 4px 9px; border-radius: 999px; background: rgba(255,255,255,.94); color: #45546d; font-size: 10px; text-overflow: ellipsis; white-space: nowrap; }.cover-index { position: absolute; left: 10px; bottom: 9px; padding: 3px 7px; border-radius: 5px; background: rgba(255,255,255,.9); color: #587098; font: 9px ui-monospace, SFMono-Regular, Menlo, monospace; letter-spacing: .04em; }.cover-media { position: absolute; right: 10px; bottom: 9px; border: 0; border-radius: 999px; padding: 5px 10px; background: rgba(31, 43, 65, .82); color: #fff; font-size: 10px; cursor: pointer; }
.product-content { flex: 1; display: flex; flex-direction: column; padding: 12px 14px 13px; }.product-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 7px; }.product-heading :deep(.el-tag) { flex: 0 0 auto; }.product-name { min-height: 38px; display: -webkit-box; overflow: hidden; color: #1a2a46; font-size: 13px; font-weight: 680; line-height: 1.45; -webkit-box-orient: vertical; -webkit-line-clamp: 2; }.sku-row { display: flex; gap: 6px; align-items: center; min-height: 22px; margin-top: 1px; color: #8490a5; font-size: 10.5px; }.sku-row span:first-child { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }.sku-row i { color: #c4ccd8; font-style: normal; }
.product-metrics { display: grid; grid-template-columns: 1.1fr 1fr .95fr; gap: 8px; margin-top: 12px; }.product-metric { min-width: 0; display: flex; flex-direction: column; gap: 3px; }.product-metric > span { color: #8a96a9; font-size: 10.5px; }.product-metric > b { overflow: hidden; color: #243550; font-size: 13px; font-variant-numeric: tabular-nums; text-overflow: ellipsis; white-space: nowrap; }.product-metric > b.profit-value { color: #07966e; }.product-metric > b.unknown { color: #9aa5b4; font-weight: 500; }.product-metric small { overflow: hidden; color: #9aa4b4; font-size: 9.5px; text-overflow: ellipsis; white-space: nowrap; }.qualification :deep(.el-tag) { max-width: 100%; align-self: flex-start; }.gap-note { display: flex; gap: 6px; min-height: 42px; margin: 11px 0 10px; padding: 8px 9px; border-top: 1px solid #edf0f5; color: #61718b; font-size: 10.5px; line-height: 1.5; overflow-wrap: anywhere; }.gap-icon { flex: 0 0 auto; color: #7488aa; }.gap-note.clear { color: #137c67; }.gap-note.clear .gap-icon { color: #18a57a; }.product-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: auto; }.product-actions :deep(.el-button) { min-width: 0; margin: 0; }
.list-card, .panel-card { overflow: hidden; border: 1px solid #e3eaf3; border-radius: 12px; background: #fff; }.panel-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 16px 18px 12px; }.panel-heading h2 { margin: 0; color: #203251; font-size: 15px; }.panel-heading p { margin: 5px 0 0; color: #7d8aa0; font-size: 11.5px; }.panel-heading-actions { display: flex; align-items: center; gap: 8px; }.table-sub { margin-top: 3px; color: #8995a8; font-size: 10.5px; }.score-text { color: #2c6ce2; font-size: 14px; }.list-product { display: flex; gap: 10px; align-items: center; min-width: 0; }.list-product img, .list-thumb-empty { width: 54px; height: 48px; flex: 0 0 auto; object-fit: contain; border-radius: 7px; background: #edf1f6; }.list-thumb-empty { display: grid; place-items: center; color: #91a0b4; font-size: 22px; }.list-product b { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }.list-product small { display: block; margin-top: 3px; color: #8995a8; font-size: 10px; }
.import-panel { padding-bottom: 18px; }.import-hint { margin: 0 18px 14px; }.import-controls { display: grid; grid-template-columns: minmax(180px, 1fr) minmax(170px, .8fr) minmax(220px, 1.2fr) auto; gap: 12px; align-items: end; padding: 2px 18px 14px; }.file-field input { width: 100%; box-sizing: border-box; padding: 5px; border: 1px solid #dce4ee; border-radius: 7px; color: #66758d; font-size: 11px; }.file-field small { color: #8b97a9; }.import-actions { display: flex; gap: 7px; white-space: nowrap; }.import-result { margin: 8px 18px 0; padding: 13px; border: 1px solid #e5ebf3; border-radius: 9px; background: #fbfcfe; }.result-heading { display: flex; justify-content: space-between; align-items: center; color: #283955; font-size: 12.5px; }.result-heading span { color: #8794a7; font-size: 10.5px; }.import-stats { display: flex; flex-wrap: wrap; gap: 20px; margin: 10px 0; color: #697890; font-size: 11px; }.import-stats b { color: #20304e; font-size: 13px; }.muted-line { color: #8995a7; font-size: 11px; }.error-table { margin-top: 10px; }
.source-stat-row { display: flex; flex-wrap: wrap; gap: 8px; padding: 0 18px 12px; color: #738099; font-size: 11px; }.source-stat-row span { padding: 4px 8px; border: 1px solid #e8edf4; border-radius: 999px; background: #fafbfd; }.source-stat-row b { margin-left: 3px; color: #273754; }
.dialog-info { margin-bottom: 16px; }.form-two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 0 12px; }.media-dialog { max-height: 66vh; overflow-y: auto; }.media-preview-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(125px, 1fr)); gap: 10px; align-items: start; }.media-preview { position: relative; height: 120px; overflow: hidden; border: 1px solid #e6ebf2; border-radius: 9px; background: #f3f6fa; }.media-preview img { width: 100%; height: 100%; object-fit: contain; }.media-preview span { position: absolute; left: 6px; bottom: 6px; padding: 2px 6px; border-radius: 4px; background: rgba(255,255,255,.9); color: #64728a; font-size: 9px; }.video-list { display: grid; gap: 8px; margin-top: 12px; color: #34435c; font-size: 12px; }.video-item video { display: block; width: min(100%, 520px); max-height: 280px; border-radius: 8px; background: #101827; }.video-item a { color: #2866df; }.media-editor-title { display: flex; justify-content: space-between; margin: 0 0 8px; color: #35445e; font-size: 12px; }.media-editor-title span { color: #8a96a8; font-size: 10.5px; }
@media (max-width: 1100px) { .summary-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }.product-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }.condition-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }.condition-actions { justify-content: flex-end; }.import-controls { grid-template-columns: 1fr 1fr; } }
@media (max-width: 680px) { .summary-grid { grid-template-columns: 1fr 1fr; gap: 8px; }.summary-card { min-height: 82px; gap: 9px; padding: 10px; }.summary-icon { width: 34px; height: 34px; }.summary-copy b { font-size: 20px; }.summary-copy small { font-size: 9.5px; }.section-nav { align-items: flex-start; flex-direction: column; padding-bottom: 6px; }.section-tabs { width: 100%; gap: 16px; }.view-switch { align-self: flex-end; }.condition-grid { grid-template-columns: 1fr; }.condition-actions { justify-content: flex-end; }.product-grid { grid-template-columns: 1fr; }.product-cover { height: 210px; }.bucket-nav { align-items: flex-start; flex-direction: column; gap: 2px; }.display-count { align-self: flex-end; }.panel-heading { align-items: flex-start; flex-direction: column; }.panel-heading-actions { width: 100%; justify-content: flex-end; flex-wrap: wrap; }.import-controls { grid-template-columns: 1fr; }.form-two-col { grid-template-columns: 1fr; }.product-metrics { grid-template-columns: 1fr 1fr 1fr; }.source-stat-row { gap: 5px; } }
</style>
