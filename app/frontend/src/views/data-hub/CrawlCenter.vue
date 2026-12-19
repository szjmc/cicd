<template>
  <div class="cb-page">
    <PageHeader title="爬虫采集中心"
      description="目标平台、采集规则、字段、URL 模板、频率、并发、频控、队列、登录状态、结果、重试、日志与质量。合规是硬约束：必须遵守 robots、必须填写合规说明，登录态仅允许公开页或已授权账号——绕过验证码与访问控制不在功能范围内。">
      <template #meta>
        <el-tag size="small" type="info">数据源：/datahub/crawl-tasks</el-tag>
        <el-tag size="small" type="success">保留原始值 / 来源 URL / 采集时间</el-tag>
      </template>
      <template #actions>
        <el-button size="small" @click="showScript = true">爬虫脚本与用法</el-button>
        <el-button size="small" @click="load">刷新</el-button>
        <el-button v-permission="buttonPermissionCode('/data-hub/crawl', 'create-crawl-task')" size="small" type="primary" @click="dlg = true">新建采集任务</el-button>
      </template>
    </PageHeader>

    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">Amazon 公开页面采集</h3><el-tag size="small" type="warning">仅限授权沙箱调研</el-tag></div>
      <div class="cb-card-body">
        <el-alert v-if="sandboxInfo && !sandboxInfo.enabled" type="warning" :closable="false" show-icon
                  style="margin-bottom:12px" :title="sandboxInfo.reason || '沙箱页面采集当前不可用'"
                  :description="sandboxDetail || '如需启用，请由管理员配置沙箱环境变量后重启后端。'" />
        <el-alert v-else-if="sandboxInfo && sandboxInfo.enabled && !sandboxInfo.run_enabled"
                  type="warning" :closable="false" show-icon style="margin-bottom:12px"
                  :title="sandboxInfo.reason || '沙箱快照可查看，但未开启在页面触发真实抓取'"
                  :description="sandboxDetail || '如需开启抓取，请由管理员设置 AMZ_SANDBOX_UI_RUN=1 后重启后端。'" />
        <el-alert v-else-if="sandboxInfo && sandboxInfo.enabled" type="success" :closable="false" show-icon
                  style="margin-bottom:12px" title="沙箱页面采集已启用" />
        <div class="scheme">
          <p class="scheme-intro">商品详情、关键词搜索与报价 · 遵守 robots，遇风控停止。仅供沙箱技术调研，详情写入独立 SQLite，搜索与报价仅当次显示，不同步到正式商品资产或选品。</p>
          <el-form class="collect-form" label-position="top" size="small" @submit.prevent="runAmazon">
            <div class="collect-fields">
            <el-form-item class="type-field" label="获取类型"><el-select v-model="amazonForm.action" aria-label="获取类型" style="width:100%">
              <el-option label="商品详情（ASIN）" value="pdp" />
              <el-option label="关键词搜索" value="search" />
              <el-option label="自动串联：搜索 → 详情 → 可选报价" value="chain" />
              <el-option label="报价（ASIN）" value="offers" />
            </el-select></el-form-item>
            <el-form-item v-if="!['search', 'chain'].includes(amazonForm.action)" class="query-field" label="ASIN"><el-input v-model="amazonForm.asin" maxlength="10" placeholder="输入 10 位 ASIN" /></el-form-item>
            <template v-else>
              <el-form-item class="query-field" label="关键词"><el-input v-model="amazonForm.keyword" maxlength="100" placeholder="输入搜索关键词" /></el-form-item>
              <el-form-item class="page-field" label="页码"><el-input-number v-model="amazonForm.page" :min="1" :max="10" /></el-form-item>
            </template>
              <el-form-item v-if="amazonForm.action === 'chain'" label="最多 ASIN"><el-input-number v-model="amazonForm.max_asins" :min="1" :max="20" /></el-form-item>
              <el-form-item v-if="amazonForm.action === 'chain'" label="卖家报价"><el-checkbox v-model="amazonForm.with_offers">尝试获取报价</el-checkbox></el-form-item>
            </div>
            <div v-if="amazonForm.action === 'chain'" class="scheme-note">仅采集当前搜索页：最多 20 个 ASIN，单线程串行；实际数量取决于页面结果。风控时记录并跳过，不自动重试；耗时可能较长，请保持页面打开。</div>
            <div class="collect-actions">
              <el-button v-permission="buttonPermissionCode('/data-hub/crawl', 'run-crawl-task')" type="primary" size="small" :loading="amazonBusy" @click="runAmazon">获取公开页面数据</el-button>
              <el-button size="small" @click="openScheme('amazon_local')">查看方案说明</el-button>
            </div>
          </el-form>
          <el-alert v-if="amazonMessage" style="margin-top:12px" :type="amazonSuccess ? 'success' : 'warning'" :closable="false" show-icon :title="amazonMessage" />
          <div v-for="(failure, i) in chainFailures" :key="i" class="ex">{{ failure.asin }} · {{ failure.stage }}：{{ failure.error }}{{ failure.status_code ? `（HTTP ${failure.status_code}）` : '' }}</div>
          <div v-if="amazonRows.length" class="result-toolbar">
            <el-input v-model="amazonFilter" clearable size="small" placeholder="筛选 ASIN / 标题" class="result-filter" />
            <el-button v-if="auth.has(buttonPermissionCode('/data-hub/crawl', 'import-crawl-results'))" v-permission="buttonPermissionCode('/data-hub/crawl', 'run-crawl-task')" size="small" type="primary" :disabled="!importableAsins.length || !amazonImportToken" @click="openImport('all')">一键导入本次全部（{{ importableAsins.length }}）</el-button>
            <el-button v-if="auth.has(buttonPermissionCode('/data-hub/crawl', 'import-crawl-results'))" v-permission="buttonPermissionCode('/data-hub/crawl', 'run-crawl-task')" size="small" :disabled="!selectedAsins.length || !amazonImportToken" @click="openImport('selected')">导入已选（{{ selectedAsins.length }}）</el-button>
          </div>
          <p v-if="amazonRows.length" class="scheme-note">价格未换汇；美国站单独“$”按约定显示 USD，明确币种优先。导入写入所选数据集的标准化记录，不自动更新统一商品资产。</p>
          <p v-if="amazonRows.length" class="scheme-note">“月销量走势”每月取一次公开页面的“近月购买提示”下限（如 1K+ bought in past month），是区间下限信号，不等于精确销量；每月采集一次即新增一个观测点。</p>
          <el-table v-if="amazonRows.length" :data="filteredAmazonRows" size="small" border style="margin-top:12px" @selection-change="onAmazonSelection">
            <el-table-column type="selection" width="65" :selectable="(row: any) => !!row.asin && !!row.title" />
            <el-table-column label="ASIN / 标题 / 品牌" min-width="280"><template #default="{ row }">
              <div class="product-cell"><img v-if="safeImage(row.image_url)" :src="row.image_url" alt="商品图片" class="product-img" referrerpolicy="no-referrer" @error="imageError" /><span v-else class="image-empty">无图</span>
                <div><strong>{{ row.title || '未知' }}</strong><div class="product-meta">{{ row.asin || '未知 ASIN' }} · {{ row.brand || row.specifications?.Brand || row.snapshot_data?.specifications?.Brand || '品牌未知' }}</div></div></div>
            </template></el-table-column>
            <el-table-column label="快照日期 / 来源" min-width="125"><template #default="{ row }">{{ row.snapshot_date || '未知' }}<div class="product-meta">{{ row.source || amazonForm.action }}</div></template></el-table-column>
            <el-table-column label="售价 / 卖家" min-width="135"><template #default="{ row }"><div class="nowrap">{{ observedPrice(row) }}</div><div class="product-meta">{{ observedCurrency(row) }} · {{ row.buybox_seller_name || row.seller || '卖家未知' }}</div></template></el-table-column>
            <el-table-column label="配送方式" width="95"><template #default="{ row }">{{ fulfillmentMethod(row) }}</template></el-table-column>
            <el-table-column label="月销量走势" width="150">
              <template #default="{ row }"><MonthlyWave :points="row.monthly_sales || []" /></template>
            </el-table-column>
            <el-table-column label="详情" width="95"><template #default="{ row }"><el-button size="small" text type="primary" @click="showAmazonDetail(row)">查看详情</el-button></template></el-table-column>
            <el-table-column label="评分 / 评论 / 解析方式" min-width="130"><template #default="{ row }">{{ row.rating == null ? '评分未知' : `★ ${row.rating}` }} · {{ row.review_count == null ? '评论数未知' : `${row.review_count} 评` }}<div class="product-meta">{{ row.parse_method || '解析方式未知' }}</div></template></el-table-column>
          </el-table>
          <div v-if="amazonJson" class="result-json"><strong>清洗后的 PDP JSON</strong><pre class="cmd">{{ amazonJson }}</pre></div>
        </div>

      </div>
    </section>

    <!-- ─────────── 新采集策略：畅销榜 / 热门畅销词 ─────────── -->
    <section class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">采集策略</h3>
        <el-tag size="small" type="success">真实抓取 · 遵守 robots</el-tag>
      </div>
      <div class="cb-card-body">
        <div class="scheme">
          <p class="scheme-intro">
            畅销榜（Best Sellers）与热门畅销词（自然流量词）两条真实抓取策略。
            只抓 robots 明确允许的公开页；遇验证码/风控立即停止并如实记录，不重试、不绕过。
            所有字段均取自页面实际内容，抓不到就留空，绝不补 0 或估算。
          </p>
          <el-form class="collect-form" label-position="top" size="small" @submit.prevent="runStrategy">
            <div class="collect-fields">
              <el-form-item class="type-field" label="采集策略">
                <el-select v-model="strategyForm.strategy" aria-label="采集策略" style="width:100%">
                  <el-option label="畅销榜（Best Sellers）" value="BESTSELLERS" />
                  <el-option label="热门畅销词（自然流量词）" value="KEYWORDS" />
                </el-select>
              </el-form-item>
              <template v-if="strategyForm.strategy === 'BESTSELLERS'">
                <el-form-item class="query-field" label="类目 slug">
                  <el-input v-model="strategyForm.category" placeholder="如 electronics；留空则只列可抓类目（类目索引）" />
                </el-form-item>
                <el-form-item class="page-field" label="最多条目">
                  <el-input-number v-model="strategyForm.limit" :min="1" :max="100" />
                </el-form-item>
              </template>
              <template v-else>
                <el-form-item class="query-field" label="种子关键词（逗号分隔）">
                  <el-input v-model="strategyForm.seedsText" placeholder="wireless earbuds, bluetooth speaker" />
                </el-form-item>
                <el-form-item class="page-field" label="搜索页码">
                  <el-input-number v-model="strategyForm.page" :min="1" :max="10" />
                </el-form-item>
              </template>
            </div>
            <div class="collect-actions">
              <el-button v-permission="buttonPermissionCode('/data-hub/crawl', 'run-crawl-task')" type="primary" size="small" :loading="strategyBusy" @click="runStrategy">执行采集</el-button>
              <el-button size="small" @click="loadObserved">刷新已采集</el-button>
            </div>
          </el-form>
          <el-alert v-if="strategyMessage" style="margin-top:12px" :type="strategyOk ? 'success' : 'warning'"
                    :closable="false" show-icon :title="strategyMessage" />
          <div v-for="(f, i) in strategyFailures" :key="i" class="ex">
            {{ f.seed || f.url || '—' }}：{{ f.note || f.error || '抓取失败' }}
          </div>
          <p v-if="strategyForm.strategy === 'KEYWORDS'" class="scheme-note">
            自然流量词来自搜索结果页的「相关搜索」区块，每条都带可回溯的来源 URL。
            页面不提供搜索量，因此结果<strong>不含</strong>搜索量、排名分或转化率等任何估算指标。
          </p>
        </div>
      </div>
    </section>

    <!-- 类目索引（未填类目 slug 时返回的是「有哪些榜单可抓」，不是榜单条目） -->
    <section v-if="strategyResult.strategy === 'BESTSELLERS' && strategyResult.mode === 'CATEGORY_INDEX'" class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">可抓类目（类目索引）</h3>
        <el-tag size="small" type="info">{{ strategyResult.count }} 个类目 · 非榜单条目，不写入观测</el-tag>
      </div>
      <div class="cb-card-body">
        <p class="scheme-note">
          「类目 slug」留空时抓到的是<strong>类目索引</strong>：有哪些榜单可以抓。
          它不是榜单条目（没有名次、ASIN、价格、评分），所以下面不会显示那些列，也<strong>不会</strong>写入观测。
          选一个类目（或直接在上方输入 slug）再执行，才能抓到该类目的畅销榜条目。
        </p>
        <el-table :data="strategyResult.items" size="small" border>
          <el-table-column label="类目 slug" width="180" prop="slug" class-name="cell-nowrap" />
          <el-table-column label="名称" min-width="160" prop="label" />
          <el-table-column label="榜单页面" min-width="300" show-overflow-tooltip>
            <template #default="{ row }">
              <a :href="row.url" target="_blank" rel="noopener noreferrer">{{ row.url }}</a>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="130" align="center">
            <template #default="{ row }">
              <el-button v-permission="buttonPermissionCode('/data-hub/crawl', 'run-crawl-task')" size="small" type="primary" text @click="pickCategory(row.slug)">抓这个类目的榜单</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- 畅销榜结果 -->
    <section v-if="strategyResult.strategy === 'BESTSELLERS' && strategyResult.mode !== 'CATEGORY_INDEX' && strategyResult.items?.length" class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">畅销榜结果</h3>
        <el-tag size="small" type="info">{{ strategyResult.count }} 条 · 已写入观测 {{ strategyResult.stored ?? 0 }} 条</el-tag>
      </div>
      <div class="cb-card-body">
        <p class="scheme-note">
          下表展示<strong>本次抓取实际拿到的全部字段</strong>：名次、ASIN、标题、价格与价格原文、币种、评分、评论数、
          图片、商品页链接、榜单来源页、快照日期。页面没给的字段一律显示「未采集」，不做补零或估算。
        </p>
        <el-table :data="strategyResult.items" size="small" border>
          <el-table-column label="图片" width="58">
            <template #default="{ row }">
              <img v-if="safeImage(row.image_url)" :src="row.image_url" alt="商品图片" class="thumb-img" referrerpolicy="no-referrer" @error="imageError" />
              <span v-else class="image-empty">—</span>
            </template>
          </el-table-column>
          <el-table-column label="名次" width="56" align="center">
            <template #default="{ row }">{{ row.rank != null ? `#${row.rank}` : '—' }}</template>
          </el-table-column>
          <el-table-column label="ASIN" width="94" prop="asin" class-name="asin-cell" />
          <el-table-column label="标题" min-width="180" show-overflow-tooltip prop="title" />
          <el-table-column label="价格" width="84" align="right">
            <template #default="{ row }">{{ row.price != null ? `${row.price} ${row.currency || ''}` : '未采集' }}</template>
          </el-table-column>
          <el-table-column label="价格原文" width="78" align="right" class-name="cell-nowrap">
            <template #default="{ row }">{{ row.price_raw || '未采集' }}</template>
          </el-table-column>
          <el-table-column label="评分" width="58" align="right">
            <template #default="{ row }">{{ row.rating != null ? row.rating : '未采集' }}</template>
          </el-table-column>
          <el-table-column label="评论数" width="80" align="right">
            <template #default="{ row }">{{ row.review_count != null ? row.review_count.toLocaleString() : '未采集' }}</template>
          </el-table-column>
          <el-table-column label="商品页" width="68" align="center">
            <template #default="{ row }">
              <a v-if="row.url && /^https:\/\/www\.amazon\.com\//.test(row.url)" :href="row.url" target="_blank" rel="noopener noreferrer">商品页</a>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column label="榜单来源页" width="86" align="center">
            <template #default="{ row }">
              <a v-if="row.source_url && /^https:\/\/www\.amazon\.com\//.test(row.source_url)" :href="row.source_url" target="_blank" rel="noopener noreferrer">来源页</a>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column label="快照日期" width="94" prop="snapshot_date" class-name="cell-nowrap" />
        </el-table>
      </div>
    </section>

    <!-- 热门畅销词结果 -->
    <section v-if="strategyResult.strategy === 'KEYWORDS' && strategyResult.items?.length" class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">热门畅销词（自然流量词）</h3>
        <el-tag size="small" type="info">{{ strategyResult.count }} 个 · 已写入观测 {{ strategyResult.stored ?? 0 }} 条</el-tag>
      </div>
      <div class="cb-card-body">
        <el-table :data="strategyResult.items" size="small" border>
          <el-table-column label="#" width="60" align="center">
            <template #default="{ row }">{{ row.position ?? '—' }}</template>
          </el-table-column>
          <el-table-column label="关键词" min-width="220" prop="keyword" />
          <el-table-column label="来源种子词" width="150" prop="seed_keyword" />
          <el-table-column label="来源" width="140" prop="source" class-name="cell-nowrap" />
          <el-table-column label="来源页面" min-width="230" show-overflow-tooltip class-name="cell-nowrap">
            <template #default="{ row }">{{ row.source_url }}</template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- 已采集榜单（落库的观测点，含全部字段） -->
    <section v-if="observedRankings.length" class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">已采集榜单（观测落库）</h3>
        <el-tag size="small" type="info">{{ observedRankings.length }} 条</el-tag>
      </div>
      <div class="cb-card-body">
        <p class="scheme-note">
          这些是<strong>已经写入观测表</strong>的榜单条目，字段与「畅销榜结果」一致，另含类目与观测时间。
          点「刷新已采集」可重新拉取。
        </p>
        <el-table :data="observedRankings" size="small" border>
          <el-table-column label="类目" width="96" prop="category" class-name="cell-nowrap" />
          <el-table-column label="图片" width="58">
            <template #default="{ row }">
              <img v-if="safeImage(row.image_url)" :src="row.image_url" alt="商品图片" class="thumb-img" referrerpolicy="no-referrer" @error="imageError" />
              <span v-else class="image-empty">—</span>
            </template>
          </el-table-column>
          <el-table-column label="名次" width="56" align="center">
            <template #default="{ row }">{{ row.rank != null ? `#${row.rank}` : '—' }}</template>
          </el-table-column>
          <el-table-column label="ASIN" width="94" prop="asin" class-name="asin-cell" />
          <el-table-column label="标题" min-width="180" show-overflow-tooltip prop="title" />
          <el-table-column label="价格" width="84" align="right">
            <template #default="{ row }">{{ row.price != null ? `${row.price} ${row.currency || ''}` : '未采集' }}</template>
          </el-table-column>
          <el-table-column label="价格原文" width="78" align="right" class-name="cell-nowrap">
            <template #default="{ row }">{{ row.price_raw || '未采集' }}</template>
          </el-table-column>
          <el-table-column label="评分" width="58" align="right">
            <template #default="{ row }">{{ row.rating != null ? row.rating : '未采集' }}</template>
          </el-table-column>
          <el-table-column label="评论数" width="80" align="right">
            <template #default="{ row }">{{ row.review_count != null ? row.review_count.toLocaleString() : '未采集' }}</template>
          </el-table-column>
          <el-table-column label="商品页" width="68" align="center">
            <template #default="{ row }">
              <a v-if="row.product_url && /^https:\/\/www\.amazon\.com\//.test(row.product_url)" :href="row.product_url" target="_blank" rel="noopener noreferrer">商品页</a>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column label="榜单来源页" width="86" align="center">
            <template #default="{ row }">
              <a v-if="row.source_url && /^https:\/\/www\.amazon\.com\//.test(row.source_url)" :href="row.source_url" target="_blank" rel="noopener noreferrer">来源页</a>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column label="快照日期" width="94" prop="snapshot_date" class-name="cell-nowrap" />
        </el-table>
      </div>
    </section>

    <!-- 已采集关键词（落库的观测点，含全部字段） -->
    <section v-if="observedKeywords.length" class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">已采集关键词（观测落库）</h3>
        <el-tag size="small" type="info">{{ observedKeywords.length }} 条</el-tag>
      </div>
      <div class="cb-card-body">
        <el-table :data="observedKeywords" size="small" border>
          <el-table-column label="位置" width="60" align="center">
            <template #default="{ row }">{{ row.position ?? '—' }}</template>
          </el-table-column>
          <el-table-column label="关键词" min-width="220" prop="keyword" />
          <el-table-column label="来源种子词" width="150" prop="seed_keyword" />
          <el-table-column label="来源类型" width="132" prop="source_type" class-name="cell-nowrap" />
          <el-table-column label="来源页面" min-width="230" show-overflow-tooltip class-name="cell-nowrap">
            <template #default="{ row }">
              <a v-if="row.source_url && /^https:\/\/www\.amazon\.com\//.test(row.source_url)" :href="row.source_url" target="_blank" rel="noopener noreferrer">{{ row.source_url }}</a>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column label="快照日期" width="94" prop="snapshot_date" class-name="cell-nowrap" />
        </el-table>
      </div>
    </section>

    <!-- 已采集的词频概览 -->
    <section v-if="keywordSummary.total_observations" class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">已采集关键词概览</h3></div>
      <div class="cb-card-body">
        <p class="scheme-note">
          总观测 {{ keywordSummary.total_observations }} 条 · 唯一词 {{ keywordSummary.unique_keywords }} 个。
          高频词 = 被多个种子词共同带出的词，是选品时更稳的自然流量信号。
        </p>
        <el-table :data="keywordSummary.top_keywords || []" size="small" border>
          <el-table-column label="关键词" min-width="240" prop="keyword" />
          <el-table-column label="被观测次数" width="130" align="right" prop="observations" />
        </el-table>
      </div>
    </section>

    <section class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">采集任务</h3></div>
      <div class="cb-card-body tight">
        <el-table :data="rows" size="small" border>
          <el-table-column prop="name" label="任务" min-width="160" />
          <el-table-column prop="target_url" label="目标 URL" min-width="175" />
          <el-table-column label="频率 / 并发 / 频控" width="150">
            <template #default="{ row }">{{ row.frequency }} · {{ row.concurrency }} · {{ row.rate_limit_per_min }}/min</template>
          </el-table-column>
          <el-table-column label="登录态" width="100">
            <template #default="{ row }"><el-tag size="small" type="info">{{ row.login_state }}</el-tag></template>
          </el-table-column>
          <el-table-column label="robots" width="75">
            <template #default="{ row }"><el-tag size="small" :type="row.respect_robots ? 'success' : 'danger'">{{ row.respect_robots ? '遵守' : '拒绝' }}</el-tag></template>
          </el-table-column>
          <el-table-column label="队列" width="80"><template #default="{ row }"><StatusTag :status="row.queue_state" /></template></el-table-column>
          <el-table-column label="最近一次" min-width="160">
            <template #default="{ row }">
              <span v-if="row.last_result" class="mono">
                {{ row.last_result.parsed_ok }}/{{ row.last_result.pages }} 页 ·
                {{ adapterLabel(row.last_result.adapter) }}
              </span>
              <span v-else class="hint">未执行</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="160">
            <template #default="{ row }">
              <el-button v-permission="buttonPermissionCode('/data-hub/crawl', 'run-crawl-task')" size="small" text @click="run(row)">沙箱回放</el-button>
              <el-button size="small" text @click="openRecords(row)">结果</el-button>
              <el-button size="small" text @click="copyCmd(row)">回传命令</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <section v-if="previewEnabled || previewError" class="cb-card">
      <div class="cb-card-head">
        <h3 class="cb-card-title">Amazon SQLite 沙箱预览</h3>
        <el-tag size="small" type="warning">仅预览 · 非正式数据中心</el-tag>
      </div>
      <div class="cb-card-body">
        <el-alert type="info" :closable="false" show-icon
          title="独立的本地快照，不自动同步到正式商品资产或选品工作台；缺失价格显示为未知。" />
        <el-alert v-if="previewError" style="margin-top:10px" type="error" :closable="false" show-icon :title="previewError" />
        <el-button v-if="previewError" size="small" style="margin-top:8px" @click="loadPreview">重试读取</el-button>
        <el-button v-if="auth.has(buttonPermissionCode('/data-hub/crawl', 'import-crawl-results')) && previewImportAsins.length" v-permission="buttonPermissionCode('/data-hub/crawl', 'run-crawl-task')" size="small" type="primary" style="margin-top:10px" @click="openImport('snapshot')">一键导入国外数据池（{{ previewImportAsins.length }} 个 ASIN）</el-button>
        <p v-if="previewImportAsins.length" class="scheme-note">来源：下方沙箱快照；目标：所选正式国外数据集。最多 100 条，同一 ASIN 取最新日期；仅导入已获许可的数据。</p>
        <el-table v-if="!previewError" :data="previewRows" size="small" border style="margin-top:12px" empty-text="暂无快照：请先使用本地 Amazon 脚本采集。">
          <el-table-column label="图片" width="78"><template #default="{ row }"><img v-if="safeImage(row.image_url)" :src="row.image_url" alt="商品图片" class="product-img" referrerpolicy="no-referrer" @error="imageError" /><span v-else>未知</span></template></el-table-column>
          <el-table-column prop="asin" label="ASIN" width="100" class-name="asin-cell" />
          <el-table-column prop="title" label="商品名称" min-width="142" show-overflow-tooltip />
          <el-table-column label="页面原价（未换汇）" min-width="110"><template #default="{ row }"><div class="nowrap">{{ observedPrice(row) }}</div><div class="product-meta">{{ observedCurrency(row) }}</div></template></el-table-column>
          <el-table-column prop="availability" label="库存状态" width="90" />
          <el-table-column prop="snapshot_date" label="快照日期" width="92" class-name="cell-nowrap" />
          <el-table-column label="采集阶段" width="75"><template #default="{ row }">{{ row.source || '旧快照' }}</template></el-table-column>
          <el-table-column label="配送方式" width="80"><template #default="{ row }">{{ fulfillmentMethod(row) }}</template></el-table-column>
          <el-table-column label="月销量走势" width="150">
            <template #default="{ row }"><MonthlyWave :points="row.monthly_sales || []" /></template>
          </el-table-column>
          <el-table-column label="详情" width="80"><template #default="{ row }"><el-button size="small" text type="primary" @click="showAmazonDetail(row)">查看详情</el-button></template></el-table-column>
          <el-table-column label="来源" width="70"><template #default="{ row }"><a v-if="row.url && /^https:\/\/www\.amazon\.com\//.test(row.url)" :href="row.url" target="_blank" rel="noopener noreferrer">公开页</a><span v-else>—</span></template></el-table-column>
        </el-table>
      </div>
    </section>

    <el-dialog v-model="amazonDetailVisible" title="Amazon 商品详情" width="min(900px, 94vw)" destroy-on-close>
      <el-alert type="info" :closable="false" show-icon title="显示本次采集或沙箱快照中实际保存的字段；搜索结果不等同于 PDP 详情，未获取的字段显示未采集。" />
      <div v-if="amazonDetail" class="detail-content">
        <div class="detail-heading">
          <img v-if="safeImage(amazonDetail.main_image || amazonDetail.image_url)" :src="amazonDetail.main_image || amazonDetail.image_url" class="detail-image" alt="商品主图" referrerpolicy="no-referrer" @error="imageError" />
          <div><strong>{{ amazonDetail.title || '商品标题未采集' }}</strong><div class="product-meta">ASIN：{{ amazonDetail.asin || '未采集' }} · 数据来源：{{ amazonDetail.source || '本次结果' }} · 日期：{{ amazonDetail.snapshot_date || '未采集' }}</div></div>
        </div>
        <div class="detail-wave">
          <div class="detail-wave-head">
            <strong>按月销量走势</strong>
            <span class="product-meta">每月一个观测点，取页面“近月购买提示”的下限；非精确销量、非卖家后台订单数</span>
          </div>
          <MonthlyWave :points="detailMonthly" :width="560" :height="120" />
          <div v-if="detailMonthly.length" class="detail-wave-table">
            <div v-for="p in detailMonthly" :key="p.month" class="detail-wave-row">
              <span>{{ p.month }}</span>
              <span>≥ {{ Number(p.lower_bound || 0).toLocaleString('en-US') }}</span>
              <span class="product-meta">{{ p.label || '—' }}</span>
            </div>
          </div>
        </div>
        <el-descriptions :column="2" border size="small" class="detail-grid">
          <el-descriptions-item v-for="field in detailFields" :key="field.key" :label="field.label" :span="field.wide ? 2 : 1">
            <span class="detail-value">{{ detailValue(amazonDetail[field.key]) }}</span>
          </el-descriptions-item>
        </el-descriptions>
        <details class="detail-raw"><summary>查看完整已保存数据 / 字段来源</summary><pre class="cmd">{{ JSON.stringify(amazonDetail, null, 2) }}</pre></details>
      </div>
    </el-dialog>

    <section v-if="result" class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">最近一次采集结果</h3>
        <span class="hint">质量分 {{ result.quality_score }}</span></div>
      <div class="cb-card-body">
        <div class="kv"><span>页面 / 解析成功</span><b>{{ result.pages }} / {{ result.parsed_ok }}</b></div>
        <div class="kv"><span>数据来源</span><b>{{ adapterLabel(result.adapter) }}</b></div>
        <div class="kv"><span>异常</span><b>{{ result.exceptions?.length || 0 }} 条（进异常区，不当 0 值）</b></div>
        <div v-for="(e, i) in result.exceptions || []" :key="i" class="ex">{{ e.url }} — {{ e.issue }}</div>
        <div v-if="result.skipped?.length" class="kv">
          <span>未取数页面</span><b>{{ result.skipped.length }} 页（被拦 / 抓取失败，只留痕不建商品）</b>
        </div>
        <div v-for="(e, i) in result.skipped || []" :key="'s' + i" class="ex">
          {{ e.url }} — {{ e.value_state }}：{{ e.note }}
        </div>
      </div>
    </section>

    <section v-if="records.length" class="cb-card">
      <div class="cb-card-head"><h3 class="cb-card-title">采集记录（原文值 + 来源 + 采集时间 + 页面时间）</h3></div>
      <div class="cb-card-body tight">
        <el-table :data="records" size="small" border>
          <el-table-column prop="url" label="来源 URL" min-width="190" />
          <el-table-column prop="http_status" label="HTTP" width="75" />
          <el-table-column label="采集时间" width="125"><template #default="{ row }">{{ fmt(row.fetched_at) }}</template></el-table-column>
          <el-table-column label="页面时间" width="125"><template #default="{ row }">{{ fmt(row.source_time) }}</template></el-table-column>
          <el-table-column label="原文值" min-width="190">
            <template #default="{ row }"><span class="mono">{{ JSON.stringify(row.raw_values) }}</span></template>
          </el-table-column>
          <el-table-column label="解析后" min-width="190">
            <template #default="{ row }"><span class="mono">{{ JSON.stringify(row.parsed_fields) }}</span></template>
          </el-table-column>
          <el-table-column label="值状态 / 适配器" width="170">
            <template #default="{ row }">
              <el-tag size="small"
                :type="['OBSERVED'].includes(row.quality_flags?.value_state) ? 'success'
                  : ['BLOCKED', 'FETCH_FAILED'].includes(row.quality_flags?.value_state) ? 'danger' : 'warning'">
                {{ row.quality_flags?.value_state || 'OBSERVED' }}
              </el-tag>
              <div class="mono small">{{ adapterLabel(row.quality_flags?.adapter) }}</div>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <el-dialog v-model="importDialog" title="导入国外数据池" width="560px">
      <el-alert type="warning" :closable="false" show-icon title="仅导入已获许可的数据" description="将采集结果写入所选国外数据池的正式数据集，保存标准化记录与血缘；不会自动更新统一商品资产。相同数据集、ASIN、快照日期会跳过。" />
      <p class="scheme-note">选择本组织已配置许可说明的正式 Amazon 国外采集数据集。</p>
      <el-select v-model="targetDataset" placeholder="选择数据集" style="width:100%" :loading="targetsLoading">
        <el-option v-for="target in importTargets" :key="target.id" :value="target.id" :label="`${target.name}（${target.code}）`" />
      </el-select>
      <div v-if="!targetsLoading && !importTargets.length" class="scheme-note">
        <p>没有可选的正式目标。下方列出了每个数据集被排除的具体原因，补齐后即可在此选择：</p>
        <div v-for="item in blockedTargets" :key="item.id" class="blocked-item">
          <div class="blocked-title">{{ item.name }}（{{ item.code }}）</div>
          <ul class="blocked-reasons">
            <li v-for="reason in item.reasons" :key="reason">{{ reason }}</li>
          </ul>
        </div>
        <p v-if="!blockedTargets.length" class="scheme-note">当前组织还没有任何数据集，请先创建一个正式国外采集数据集。</p>
        <el-button v-permission="buttonPermissionCode('/data-hub/datasets', 'manage-datasets')" size="small" type="primary" @click="openQuickDataset">创建可导入数据集</el-button>
        <el-button size="small" text type="primary" @click="managementView = 'source'">管理数据源</el-button><el-button size="small" text type="primary" @click="managementView = 'dataset'">管理数据集</el-button>
        <el-button size="small" text type="primary" @click="refreshImportTargets">配置完成后刷新</el-button>
      </div>
      <p v-if="selectedTarget" class="scheme-note">来源：{{ selectedTarget.source }}<br>许可说明：{{ selectedTarget.license_note }}</p>
      <el-checkbox v-model="rightsConfirmed">我确认本次采集和导入用途符合所选数据源的许可说明</el-checkbox>
      <template #footer><el-button @click="importDialog = false">取消</el-button><el-button v-if="auth.has(buttonPermissionCode('/data-hub/crawl', 'import-crawl-results'))" v-permission="buttonPermissionCode('/data-hub/crawl', 'run-crawl-task')" type="primary" :loading="importBusy" :disabled="!targetDataset || !rightsConfirmed" @click="importSelected">确认导入国外数据池（{{ importAsins.length }} 条）</el-button></template>
    </el-dialog>

    <el-dialog :model-value="managementView !== null" :title="managementView === 'source' ? '管理国外数据源' : '管理数据集'"
      width="95%" top="3vh" destroy-on-close append-to-body @close="closeManagement">
      <div style="max-height: 75vh; overflow: auto">
        <PoolOutside v-if="managementView === 'source'" />
        <Datasets v-else-if="managementView === 'dataset'" :quick="datasetQuick" />
      </div>
      <template #footer><el-button type="primary" @click="closeManagement">完成，返回导入</el-button></template>
    </el-dialog>

    <el-dialog v-model="dlg" title="新建采集任务" width="660px">
      <el-alert type="warning" :closable="false" show-icon
        title="合规约束（后端强制校验，无法绕过）"
        description="必须遵守 robots 与站点条款；登录态仅允许 PUBLIC / AUTHORIZED_ACCOUNT；合规说明必填。绕过验证码、指纹或访问控制不在功能范围内。" />
      <el-form :model="form" label-width="120px" size="small" class="f">
        <el-form-item label="任务名称"><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="目标 URL"><el-input v-model="form.target_url" placeholder="https://shop.example.com/item/{id}" /></el-form-item>
        <el-form-item label="平台">
          <el-select v-model="form.platform_id" style="width: 100%">
            <el-option v-for="p in platforms" :key="p.id" :label="p.name" :value="p.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="采集字段"><el-input v-model="fieldsText" placeholder="title, price, currency, rating" /></el-form-item>
        <el-form-item label="频率 / 并发">
          <el-input v-model="form.frequency" style="width: 140px" />
          <el-input-number v-model="form.concurrency" :min="1" :max="8" style="margin-left: 8px" />
          <el-input-number v-model="form.rate_limit_per_min" :min="1" :max="600" style="margin-left: 8px" />
        </el-form-item>
        <el-form-item label="登录状态">
          <el-select v-model="form.login_state" style="width: 100%">
            <el-option label="PUBLIC（公开页面）" value="PUBLIC" />
            <el-option label="AUTHORIZED_ACCOUNT（已授权账号）" value="AUTHORIZED_ACCOUNT" />
          </el-select>
        </el-form-item>
        <el-form-item label="合规说明">
          <el-input v-model="form.compliance_note" type="textarea" :rows="3" placeholder="说明数据来源、授权依据、robots 策略与用途" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dlg = false">取消</el-button>
        <el-button v-permission="buttonPermissionCode('/data-hub/crawl', 'create-crawl-task')" size="small" type="primary" :loading="busy" @click="create">创建</el-button>
      </template>
    </el-dialog>
  </div>

    <el-drawer v-model="showScript" title="爬虫脚本与用法（合规优先）" size="720px">
      <el-alert type="info" :closable="false" show-icon
        title="选择本地采集方案查看用法；选择不会在服务器启动采集或保存任务配置。"
        description="两种方案均检查 robots、串行限速；遇到验证码或风控停止，不解码、不无限重试。" />
      <h4 class="d-h">采集方案</h4>
      <el-select v-model="scriptMode" style="width:100%" aria-label="采集方案">
        <el-option label="数据中心回传方案（books / Amazon）" value="datahub" />
        <el-option label="Amazon 本地调研方案（curl_cffi）" value="amazon_local" />
      </el-select>
      <template v-if="scriptMode === 'datahub'">
      <h4 class="d-h">已内置目标</h4>
      <el-table :data="scriptTargets" size="small" border>
        <el-table-column prop="name" label="目标" width="120" />
        <el-table-column prop="label" label="说明" min-width="200" />
        <el-table-column prop="compliance" label="合规结论" min-width="260" />
      </el-table>
      <h4 class="d-h">命令</h4>
      <pre class="cmd"># 1) 先准备演示目录与任务（幂等）
cd backend && python -m scripts.seed_crawl_demo

# 2) 只抓不落库，看看能拿到什么
python -m scripts.crawlers.runner --target books --pages 1 --limit 5 --dry-run

# 3) 抓完回传到本页任务（自动标准化 → 统一资产 → 价格历史）
python -m scripts.crawlers.runner --target books --pages 2 --limit 10 \
    --post http://127.0.0.1:8002 --task-id {{ cmdTaskId }}

# 4) Amazon：解析浏览器另存的商品页（不联网，不触发反爬）
python -m scripts.crawlers.runner --target amazon --html-dir ./saved_html --dry-run

# 5) Amazon 实时抓（robots 允许 /dp/；被拦就如实记 BLOCKED）
python -m scripts.crawlers.runner --target amazon --asins B08N5WRWNW --min-interval 5</pre>
      <p class="d-note">
        历史价格怎么来：商品页只给当前价，没有历史曲线。本系统每抓一次就写一条
        <code>dh_pg_price_history</code>（value_state=OBSERVED），按天跑就形成自己的历史；
        需要平台侧历史价请走官方接口（Amazon PA-API / Keepa），脚本里不伪装。
      </p>
      </template>
      <template v-else>
        <el-alert style="margin-top:14px" type="warning" :closable="false" show-icon
          title="本地技术调研示例，不用于商用或线上服务；遵守目标站点 robots 和协议。"
          description="默认写入 PostgreSQL；沙箱可显式启用 SQLite 预览。搜索和报价仅输出 JSON；快照不自动回传数据中心或选品工作台。" />
        <h4 class="d-h">本地命令（需先配置数据库）</h4>
        <pre class="cmd">cd backend/amazonCrawler
pip install -r requirements.txt
# 沙箱示例：SQLite 文件；仅用于预览
mkdir -p ../var/preview
export AMZ_SQLITE_PREVIEW=1
export AMZ_DATABASE_URL="sqlite:///../var/preview/amazon.sqlite3"
# 正式 PostgreSQL 用法及可选 PROXY_URL 参见 README
python main.py init-db
python main.py pdp --asin B09G9FPHY6
python main.py search --keyword bluetooth headphone --page 1
python main.py offers --asin B09G9FPHY6

# 新增策略：畅销榜 / 热门畅销词（自然流量词）
python main.py bestsellers --category electronics --limit 50
python main.py bestsellers
python main.py keywords --seed "wireless earbuds" "bluetooth speaker"</pre>
        <p class="d-note">遇到 403、429、503 或验证码立即停止；页面不提供历史价格，每日快照只能从开始采集时积累。</p>
        <p class="d-note">畅销榜与自然流量词只抓 robots 允许的公开页；站点软限流时会返回 HTTP 200 的截断壳页，系统会识别为「限流」而不是「无数据」，请降低频率后重试，不绕过限流。自然流量词不含搜索量——页面不提供该指标。</p>
        <p class="d-note">Amazon 有时会把价格写成缺小数点的形式（"$58308"），系统按页面自身的整数与小数片段还原，并同时保留原文供核对；页面没给出的字段一律留空，不补 0、不估算。</p>
        <p class="d-note">上方沙箱若提示「未在本环境启用」，那是<b>部署配置</b>问题（缺少 AMZ 环境变量），不是账号权限问题；只有「当前组织无权使用」才是权限限制。</p>
      </template>
    </el-drawer>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/PageHeader.vue'
import MonthlyWave from '@/components/MonthlyWave.vue'
import PoolOutside from './PoolOutside.vue'
import Datasets from './Datasets.vue'
import StatusTag from '@/components/StatusTag.vue'
import { datahubApi } from '@/api'
import { buttonPermissionCode } from '@/router/menu'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const rows = ref<any[]>([])

// ---- 新采集策略（畅销榜 / 热门畅销词） ----
const strategyForm = reactive<any>({
  strategy: 'BESTSELLERS', category: '', limit: 50, seedsText: '', page: 1,
})
const strategyBusy = ref(false)
const strategyMessage = ref('')
const strategyOk = ref(false)
const strategyFailures = ref<any[]>([])
const strategyResult = ref<any>({ strategy: '', mode: '', items: [], count: 0, stored: 0 })
const sandboxInfo = ref<any>(null)
// 把「为什么不可用」和「具体缺什么」合成一句话展示，避免只说「无权限」。
const sandboxDetail = computed(() => {
  const info = sandboxInfo.value
  if (!info) return ''
  const missing: string[] = Array.isArray(info.missing_config) ? info.missing_config : []
  const parts: string[] = []
  if (info.hint) parts.push(info.hint)
  if (missing.length) parts.push(`缺少配置：${missing.join('、')}`)
  return parts.join(' ')
})
const keywordSummary = ref<any>({ total_observations: 0, unique_keywords: 0, top_keywords: [] })
// 已落库的观测（榜单 / 关键词）：接口一直有，但页面此前没调用 → 抓到的字段看不到。
const observedRankings = ref<any[]>([])
const observedKeywords = ref<any[]>([])
const platforms = ref<any[]>([])
const records = ref<any[]>([])
const result = ref<any>(null)
const dlg = ref(false)
const busy = ref(false)
const fieldsText = ref('title, price, currency, rating')
const showScript = ref(false)
const previewRows = ref<any[]>([])
const previewEnabled = ref(false)
const previewError = ref('')
const scriptMode = ref('datahub')
const amazonForm = reactive({ action: 'pdp', asin: '', keyword: '', page: 1, max_asins: 10, with_offers: false })
const amazonBusy = ref(false)
const amazonRows = ref<any[]>([])
const chainFailures = ref<any[]>([])
const amazonJson = ref('')
const amazonDetailVisible = ref(false)
const amazonDetail = ref<any>(null)
const detailFields = [
  { key: 'parent_asin', label: '父 ASIN' }, { key: 'brand', label: '品牌' },
  { key: 'current_price', label: '当前价格' }, { key: 'currency', label: '币种' },
  { key: 'currency_evidence', label: '币种依据' },
  { key: 'price_raw', label: '页面原始价格' }, { key: 'original_price', label: '原价' },
  { key: 'discount_rate', label: '折扣率' }, { key: 'rating', label: '评分' },
  { key: 'review_count', label: '评论数' }, { key: 'bsr_rank', label: '畅销排名' },
  { key: 'bsr_category', label: '排名类目' }, { key: 'is_in_stock', label: '是否有货' },
  { key: 'availability_text', label: '库存说明' }, { key: 'fulfillment_method', label: '配送方式' },
  { key: 'fulfillment_text', label: '配送方原文', wide: true },
  { key: 'purchase_badge_last_month', label: '近月购买提示（非准确销量）', wide: true },
  { key: 'total_sales', label: '总销量（公开页通常不可得）' },
  { key: 'date_first_available', label: '页面首次上架日期（不一定是当前卖家上架时间）' },
  { key: 'buybox_seller_name', label: 'Buy Box 卖家' }, { key: 'parse_method', label: '解析方式' },
  { key: 'category_path', label: '类目路径', wide: true }, { key: 'bullet_points', label: '商品要点', wide: true },
  { key: 'description', label: '商品描述', wide: true }, { key: 'specifications', label: '商品规格', wide: true },
  { key: 'variations', label: '变体', wide: true }, { key: 'images', label: '图片链接', wide: true },
  { key: 'offer_list', label: '报价列表', wide: true }, { key: 'shipping_info', label: '配送信息', wide: true },
  { key: 'total_offers', label: '报价数量' }
]
function fulfillmentMethod (row: any) {
  const flag = row.snapshot_data?.is_fba ?? row.is_fba
  return flag === true ? 'FBA' : flag === false ? 'FBM' : '未确认'
}
const detailMonthly = computed<any[]>(() => {
  const row = amazonDetail.value
  if (!row) return []
  if (Array.isArray(row.monthly_sales) && row.monthly_sales.length) return row.monthly_sales
  // 详情来自本次采集结果时，从沙箱快照里取同一 ASIN 的月度序列。
  const hit = previewRows.value.find((p: any) => p.asin === row.asin)
  return Array.isArray(hit?.monthly_sales) ? hit.monthly_sales : []
})
function showAmazonDetail (row: any) {
  // Top-level columns keep legacy snapshots useful; JSON has the full merged snapshot when available.
  const data = row.snapshot_data && typeof row.snapshot_data === 'object' ? row.snapshot_data : {}
  const raw = data.price_raw ?? row.price_raw
  const currency = data.currency ?? row.currency ?? (typeof raw === 'string' && /(^|[^A-Za-z$])\$\s*\d/.test(raw) ? 'USD' : null)
  const fba = data.is_fba ?? row.is_fba
  amazonDetail.value = { ...row, ...data, currency, currency_evidence: (data.currency_source ?? row.currency_source) === 'page_explicit' ? '页面明确提供' : (data.currency_source ?? row.currency_source) === 'us_marketplace_dollar_rule' || (!data.currency && !row.currency && currency === 'USD') ? '美国站 $ 规则推定' : currency ? '已保存（依据未知）' : '未确认', fulfillment_method: fba === true ? 'FBA' : fba === false ? 'FBM' : '未确认', brand: data.brand ?? row.brand ?? data.specifications?.Brand ?? row.specifications?.Brand, current_price: data.current_price ?? row.current_price ?? row.price,
    availability_text: data.availability_text ?? row.availability_text ?? row.availability,
    main_image: data.main_image ?? row.main_image ?? row.image_url }
  amazonDetailVisible.value = true
}
function detailValue (value: any): string {
  if (value === null || value === undefined || value === '') return '未采集'
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (Array.isArray(value)) return value.length ? value.map(v => typeof v === 'object' ? JSON.stringify(v) : String(v)).join('\n') : '未采集'
  if (typeof value === 'object') return Object.keys(value).length ? JSON.stringify(value, null, 2) : '未采集'
  return String(value)
}

const amazonFilter = ref('')
const amazonImportToken = ref('')
const selectedAsins = ref<string[]>([])
const importAsins = ref<string[]>([])
const previewImportAsins = ref<string[]>([])
const previewImportToken = ref('')
const activeImportToken = ref('')
const importDialog = ref(false)
const managementView = ref<'source' | 'dataset' | null>(null)
function closeManagement () {
  if (managementView.value === null) return
  managementView.value = null
  void refreshImportTargets()
}
const importTargets = ref<any[]>([])
const blockedTargets = ref<any[]>([])
const datasetQuick = ref<string | null>(null)
const targetsLoading = ref(false)
const targetDataset = ref<number | null>(null)
const rightsConfirmed = ref(false)
const importBusy = ref(false)
const filteredAmazonRows = computed(() => {
  const q = amazonFilter.value.trim().toLowerCase()
  return q ? amazonRows.value.filter(row => `${row.asin || ''} ${row.title || ''}`.toLowerCase().includes(q)) : amazonRows.value
})
const importableAsins = computed(() => [...new Set(amazonRows.value.filter(row => row.asin && row.title).map(row => String(row.asin)))])
const selectedTarget = computed(() => importTargets.value.find(item => item.id === targetDataset.value))
function onAmazonSelection (rows: any[]) { selectedAsins.value = rows.map(row => row.asin).filter(Boolean) }
async function openImport (mode: 'all' | 'selected' | 'snapshot') {
  importAsins.value = mode === 'snapshot' ? [...previewImportAsins.value] : mode === 'all' ? [...importableAsins.value] : [...selectedAsins.value]
  activeImportToken.value = mode === 'snapshot' ? previewImportToken.value : amazonImportToken.value
  if (!importAsins.value.length) return
  importDialog.value = true; rightsConfirmed.value = false; targetDataset.value = null
  await refreshImportTargets()
}
async function refreshImportTargets () {
  targetsLoading.value = true
  try {
    const payload = await datahubApi.amazonImportTargets()
    // 兼容旧版数组结构；新版返回 { targets, blocked }。
    const targets = Array.isArray(payload) ? payload : (payload?.targets || [])
    importTargets.value = targets
    blockedTargets.value = Array.isArray(payload) ? [] : (payload?.blocked || [])
    if (importTargets.value.length === 1) targetDataset.value = importTargets.value[0].id
  }
  catch { importTargets.value = []; blockedTargets.value = []; ElMessage.error('无法读取可导入数据集，请检查采集及数据集管理权限') }
  finally { targetsLoading.value = false }
}
// 一键进入“创建可导入数据集”表单：自动带出国外数据池、Amazon 数据源与正式数据属性。
function openQuickDataset () {
  datasetQuick.value = `import-target-${Date.now()}`
  managementView.value = 'dataset'
}
async function importSelected () {
  if (!targetDataset.value || !rightsConfirmed.value || !activeImportToken.value) return
  importBusy.value = true
  try {
    const res = await datahubApi.importAmazonResults({dataset_id: targetDataset.value, token: activeImportToken.value,
      asins: importAsins.value, rights_confirmed: true})
    ElMessage.success(`已导入 ${res.imported} 条，重复跳过 ${res.duplicate} 条，标题缺失 ${res.missing_title} 条`)
    importDialog.value = false
  } catch (error: any) { ElMessage.error(error?.response?.data?.message || '导入失败，请检查权限、许可或重新采集') }
  finally { importBusy.value = false }
}
function observedPrice (row: any): string {
  const price = row.current_price ?? row.price
  if (price == null) return '未知'
  const raw = row.price_raw || row.snapshot_data?.price_raw || String(price)
  return String(raw)
}
function observedCurrency (row: any): string {
  const price = row.current_price ?? row.price
  if (price == null) return '币种未确认'
  const raw = row.price_raw || row.snapshot_data?.price_raw || String(price)
  const currency = row.currency || row.snapshot_data?.currency || (typeof raw === 'string' && /(^|[^A-Za-z$])\$\s*\d/.test(raw) ? 'USD' : null)
  return currency ? `币种 ${currency}` : '币种未确认'
}
function safeImage (url: unknown) {
  if (typeof url !== 'string') return false
  try { return new URL(url).protocol === 'https:' } catch { return false }
}
function imageError (event: Event) {
  const image = event.target as HTMLImageElement
  image.style.display = 'none'
  image.insertAdjacentText('afterend', '图片加载失败')
}
const amazonMessage = ref('')
const amazonSuccess = ref(false)
async function runAmazon () {
  if (amazonBusy.value) return
  if (!['search', 'chain'].includes(amazonForm.action) && !/^[A-Za-z0-9]{10}$/.test(amazonForm.asin.trim())) {
    ElMessage.warning('请输入 10 位字母数字 ASIN'); return
  }
  if (['search', 'chain'].includes(amazonForm.action) && !amazonForm.keyword.trim()) {
    ElMessage.warning('请输入关键词'); return
  }
  amazonBusy.value = true
  amazonRows.value = []
  chainFailures.value = []
  amazonJson.value = ''
  amazonImportToken.value = ''
  selectedAsins.value = []
  amazonFilter.value = ''
  amazonMessage.value = ''
  try {
    const payload = ['search', 'chain'].includes(amazonForm.action)
      ? { action: amazonForm.action, keyword: amazonForm.keyword.trim(), page: amazonForm.page,
          max_asins: amazonForm.max_asins, with_offers: amazonForm.with_offers }
      : { action: amazonForm.action, asin: amazonForm.asin.trim().toUpperCase() }
    const res = await datahubApi.runAmazonSandbox(payload)
    amazonSuccess.value = !!res.ok
    if (!res.ok) {
      amazonMessage.value = `未获取数据：${res.error || res.search_error?.error || res.message || '采集失败'}${res.status_code ? `（HTTP ${res.status_code}）` : ''}。未自动重试。`
    } else {
      amazonRows.value = Array.isArray(res.data) ? res.data.slice(0, 100) : res.data ? [res.data] : []
      if (res.action === 'run') chainFailures.value = (res.results || []).flatMap((item: any) => (item.failures || []).map((f: any) => ({ ...f, asin: item.asin })))
      amazonImportToken.value = res.import_token || ''
      if (res.action === 'pdp' && res.data) { amazonJson.value = JSON.stringify(res.parsed || res.data, null, 2); showAmazonDetail(res.data) }
      amazonMessage.value = res.action === 'pdp' ? (res.stored ? '获取成功，详情已写入下方 SQLite 沙箱预览。' : '未解析到商品标题，本次仅显示结果，未覆盖快照。')
        : res.action === 'run' ? `串联完成：${amazonRows.value.length} 条快照已写入，${chainFailures.value.length} 项失败；详见下方。`
        : `获取完成：${amazonRows.value.length} 条结果，仅本次显示。`
      if ((res.action === 'pdp' && res.stored) || res.action === 'run') {
        await loadPreview()
        mergeMonthlySeries()
      }
    }
  } catch (error: any) {
    amazonSuccess.value = false
    const status = error?.response?.status
    // 后端已经把「未启用（部署配置）」「组织不匹配（权限）」「超时」分开报了，
    // 这里优先用后端的原话，不要再笼统地说成「无权限」误导管理员。
    const detail = String(error?.response?.data?.message || '').trim()
    amazonMessage.value = detail || (status === 409 ? '已有采集正在进行，请稍后再试。'
      : status === 403 ? '当前账号无采集权限。'
      : status === 503 ? '沙箱页面采集未在本环境启用（属部署配置，不是账号权限问题）。'
      : status === 504 ? '采集超时，已停止且不会自动重试。'
      : '采集服务暂不可用，请检查登录、沙箱配置或网络。')
  } finally { amazonBusy.value = false }
}
function openScheme (mode: 'amazon_local' | 'datahub') {
  scriptMode.value = mode
  showScript.value = true
}
const cmdTaskId = ref<number | string>('<task_id>')
const scriptTargets = [
  { name: 'books', label: 'books.toscrape.com（公开示例站点）',
    compliance: 'robots.txt 404 → 按 RFC 9309 允许；站点自述供爬虫练习' },
  { name: 'amazon', label: 'Amazon 公开商品页 /dp/<ASIN>',
    compliance: 'robots 允许 /dp/；强反爬，被拦记 BLOCKED，不绕过；历史价走 PA-API / Keepa' }
]
function adapterLabel (a?: string) {
  if (!a) return '—'
  if (a.startsWith('fixture')) return '沙箱快照回放'
  if (a.startsWith('external:')) return `外部脚本 · ${a.slice(9)}`
  return a
}
async function copyCmd (row: any) {
  const cmd = `cd backend && python -m scripts.crawlers.runner --target books --pages 2 --limit 10 --post http://127.0.0.1:8002 --task-id ${row.id}`
  try {
    await navigator.clipboard.writeText(cmd)
    ElMessage.success(`已复制任务 #${row.id} 的回传命令`)
  } catch {
    ElMessage.info(cmd)
  }
}
const form = reactive<any>({ name: '', target_url: '', platform_id: null, frequency: 'daily', concurrency: 1, rate_limit_per_min: 10, login_state: 'PUBLIC', compliance_note: '' })

const fmt = (v: any) => (v ? String(v).replace('T', ' ').slice(0, 19) : '—')

// 本次采集结果行带上按月销量序列（序列来自 SQLite 的月度观测表）。
function mergeMonthlySeries () {
  const byAsin = new Map(previewRows.value.map((p: any) => [p.asin, p.monthly_sales || []]))
  amazonRows.value = amazonRows.value.map((row: any) => ({
    ...row,
    monthly_sales: byAsin.get(row.asin) || row.monthly_sales || []
  }))
}
async function loadPreview () {
  try {
    const preview = await datahubApi.amazonPreview()
    previewEnabled.value = preview.enabled
    sandboxInfo.value = {
      enabled: preview.enabled,
      run_enabled: preview.run_enabled,
      reason: preview.reason,
      hint: preview.hint,
      missing_config: preview.missing_config || [],
    }
    previewRows.value = preview.items || []
    previewImportToken.value = preview.import_token || ''
    previewImportAsins.value = preview.import_asins || []
    previewError.value = ''
  } catch (error: any) {
    previewRows.value = []
    previewImportToken.value = ''; previewImportAsins.value = []
    const status = error?.response?.status
    previewError.value = status === 401 ? '登录已失效，请重新登录后查看预览。'
      : status === 403 ? '当前账号没有数据中心查看权限。'
      : status === 503 ? 'SQLite 预览数据库暂不可用，请检查沙箱配置。'
      : '预览接口暂时不可用，请检查网络或服务状态后重试。'
  }
}
async function load () {
  await Promise.all([
    loadPreview(),
    (async () => {
      const [c, p] = await Promise.all([datahubApi.crawlTasks(), datahubApi.platforms()])
      rows.value = c || []
      platforms.value = p || []
    })()
  ])
}
async function run (row: any) {
  cmdTaskId.value = row.id
  try {
    result.value = await datahubApi.runCrawl(row.id)
    ElMessage.success(`采集完成：${result.value.parsed_ok}/${result.value.pages} 解析成功`)
    records.value = await datahubApi.crawlRecords(row.id)
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '执行失败')
  }
}
async function openRecords (row: any) {
  records.value = await datahubApi.crawlRecords(row.id)
  result.value = row.last_result ? { ...row.last_result, quality_score: row.quality_score } : null
}
async function create () {
  if (!form.name || !form.target_url || !form.compliance_note) return ElMessage.warning('名称 / URL / 合规说明必填')
  busy.value = true
  try {
    await datahubApi.createCrawl({ ...form, fields: fieldsText.value.split(',').map((s) => s.trim()).filter(Boolean) })
    ElMessage.success('已创建')
    dlg.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '创建失败')
  } finally { busy.value = false }
}
// 从类目索引里选一个类目：填入 slug 并立刻抓该类目的榜单。
async function pickCategory (slug: string) {
  strategyForm.category = slug
  await runStrategy()
}
async function runStrategy () {
  strategyBusy.value = true
  strategyMessage.value = ''
  strategyFailures.value = []
  try {
    if (strategyForm.strategy === 'BESTSELLERS') {
      const d = await datahubApi.runBestsellers({
        category: (strategyForm.category || '').trim() || null,
        limit: strategyForm.limit,
      })
      strategyResult.value = { strategy: 'BESTSELLERS', mode: d.mode || 'BESTSELLERS',
        items: d.items || [], count: d.count || 0, stored: d.stored || 0 }
      strategyOk.value = !!d.ok
      if (!d.ok) {
        strategyMessage.value = d.note || '抓取失败'
      } else if ((d.mode || 'BESTSELLERS') === 'CATEGORY_INDEX') {
        // 类目索引 ≠ 榜单条目：说清楚，免得看起来像「抓到了空数据」。
        strategyMessage.value = d.note
          || `已获取 ${d.count} 个可抓类目（类目索引）；类目索引不是榜单条目，不写入观测。填写类目 slug 后再执行即可抓到榜单条目。`
      } else {
        strategyMessage.value = `已抓取 ${d.count} 条（${d.category || ''}），写入观测 ${d.stored || 0} 条`
      }
      if (!d.ok) strategyFailures.value = [{ url: d.url, note: d.note }]
    } else {
      const seeds = (strategyForm.seedsText || '').split(/[,，\n]/).map((x: string) => x.trim()).filter(Boolean)
      if (!seeds.length) { ElMessage.warning('请至少填写一个种子关键词'); strategyBusy.value = false; return }
      const d = await datahubApi.runKeywords({ seeds, page: strategyForm.page })
      strategyResult.value = { strategy: 'KEYWORDS', items: d.items || [], count: d.count || 0, stored: d.stored || 0 }
      strategyOk.value = !!d.ok
      strategyMessage.value = d.ok
        ? `已抓取 ${d.count} 个自然流量词，写入观测 ${d.stored || 0} 条`
        : (d.note || '未取到关键词')
      strategyFailures.value = d.failures || []
    }
    await loadObserved()
  } catch (e: any) {
    strategyOk.value = false
    strategyMessage.value = e?.message || '采集请求失败'
  } finally {
    strategyBusy.value = false
  }
}

async function loadObserved () {
  try {
    keywordSummary.value = await datahubApi.keywordSummary()
  } catch {
    keywordSummary.value = { total_observations: 0, unique_keywords: 0, top_keywords: [] }
  }
  // 已落库的观测明细：抓到的字段要看得见，不能只给一个词频概览。
  try {
    observedRankings.value = (await datahubApi.observedRankings()) || []
  } catch { observedRankings.value = [] }
  try {
    observedKeywords.value = (await datahubApi.observedKeywords()) || []
  } catch { observedKeywords.value = [] }
}

onMounted(() => {
  load()
  loadObserved()
})
</script>

<style scoped>
.product-img { width: 44px; height: 44px; object-fit: contain; flex: 0 0 44px; }
.detail-heading { display:flex; gap:16px; align-items:center; margin:18px 0; }
.detail-image { width:100px; height:100px; object-fit:contain; }
.detail-grid { margin-top:16px; }
.detail-wave { margin-top: 14px; border: 1px solid var(--cb-border); border-radius: 8px; padding: 12px 14px; background: var(--cb-surface-soft); }
.detail-wave-head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
.detail-wave-table { margin-top: 10px; display: flex; flex-direction: column; gap: 3px; }
.detail-wave-row { display: grid; grid-template-columns: 90px 110px 1fr; gap: 10px; font-size: 12px; color: var(--cb-text); }
.detail-value { white-space:pre-wrap; overflow-wrap:anywhere; }
.detail-raw { margin-top:16px; }
.product-cell { display: flex; gap: 12px; align-items: center; }
:deep(.asin-cell) { white-space: nowrap; font-family: ui-monospace, monospace; }
/* 日期等固定格式的短文本不要折行：折成两行会被误读成两段内容。
   注意 el-table-column 的 class-name 落在 <td> 上，而真正排版的是内层 .cell
   （Element Plus 给 .cell 设了 word-break），所以两层都要覆盖。 */
:deep(.cell-nowrap),
:deep(.cell-nowrap .cell) { white-space: nowrap; }
.product-meta { font-size: 12px; color: #94a3b8; margin-top: 3px; }
.nowrap { white-space: nowrap; }
.image-empty { width: 48px; text-align: center; flex: 0 0 48px; color: #94a3b8; }
/* 结果表里的小缩略图 */
.thumb-img { width: 40px; height: 40px; object-fit: contain; display: block; margin: 0 auto; }
.result-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 20px; }
.result-filter { width: 240px; max-width: 100%; }
.result-json { margin-top: 12px; font-size: 13px; }
.scheme { width: 100%; min-width: 0; }
.blocked-item { border: 1px solid #eef1f4; border-radius: 6px; padding: 8px 10px; margin: 8px 0; background: #fbfcfe; }
.blocked-title { font-size: 13px; color: #1f2d3d; font-weight: 600; }
.blocked-reasons { margin: 6px 0 0; padding-left: 18px; font-size: 12px; color: #64748b; }
.scheme-intro { margin: 0 0 18px; }
.collect-fields { display: flex; flex-wrap: wrap; gap: 12px 18px; align-items: end; }
.collect-fields :deep(.el-form-item) { margin-bottom: 12px; }
.type-field { width: 220px; }
.query-field { flex: 1 1 280px; min-width: 180px; max-width: 560px; }
.page-field { width: 140px; }
.collect-actions { display: flex; gap: 4px; flex-wrap: wrap; }
@media (max-width: 640px) { .type-field, .query-field, .page-field { width: 100%; max-width: none; flex: 1 1 100%; } }
.scheme p { font-size: 13px; line-height: 1.6; color: #475569; }
.scheme .scheme-note { color: #64748b; }
.d-h { margin: 16px 0 8px; font-size: 13px; color: #1f2d3d; }
.cmd { background: #1f2d3d; color: #e6edf3; padding: 12px; border-radius: 8px;
  font-size: 12px; line-height: 1.7; overflow-x: auto; white-space: pre-wrap; }
.d-note { margin-top: 12px; font-size: 13px; color: #5a6b82; line-height: 1.8; }
.small { font-size: 11px; color: #8a97a8; }
.hint { font-size: 12px; color: #94a3b8; }
.kv { display: flex; gap: 10px; font-size: 12px; padding: 4px 0; }
.kv span { width: 150px; color: #94a3b8; }
.ex { font-size: 12px; color: #b45309; padding-left: 8px; }
.mono { font-family: ui-monospace, monospace; font-size: 11px; color: #475569; }
.f { margin-top: 12px; }
</style>
