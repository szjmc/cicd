# 产品需求文档（PRD）

> 项目：CrossBorder AI Hub · AI 跨境电商中枢平台
> 版本：**v1.1** ｜ 日期：2026-11-18 ｜ 上游：`01-需求分析报告.md` ｜ 原型：`03-产品原型图.html`
> 覆盖范围：11 个功能模块，FR 条目按模块分节（§5.1–§5.10）；**预测能力拆两个模块**——M5 销量预测引擎（§5.6）与 M6 补货预测（§5.7 FR-M6-00）
> 代码基线：Alembic head `7b1c9a24d6f1`（86 表）｜ 接口 169 条路径 / 198 个操作 ｜ 路由 50 条记录 / 48 个可见页面

---

## 1. 产品概述

### 1.1 一句话描述

一个面向中小跨境电商团队的经营中枢：**把多平台多店铺的商品、订单、库存、预测、补货、内容、客服统一到一个可审计的系统里，用可解释的算法替代经验判断**。

### 1.2 解决的问题（对应需求分析 §1）

| 痛点 | 本产品的回答 |
| --- | --- |
| 数据散、口径乱 | 统一入库（订单同步 + 日销量聚合 + 6 类数据质量标记），指标定义入库可查 |
| 问数排队 | 自然语言 → 受控 SQL，秒级返回并留档 SQL |
| 备货拍脑袋 | IP/SS/ROP/S/Q 公式化 + 7 类约束收敛，中间量全暴露 |
| 采购无留痕 | 状态机 + 提交人≠审批人 + 凭证必填 + 每阶段快照 |
| 内容产能不足 | Listing/卖点/关键词/提示词批量生成 + 合规审核 |
| 客服夜里没人 | 意图识别 + RAG + 订单事实回查 + 多语言草稿（人工确认后发送） |
| **AI 结果不可信** | MOCK 三层标注；未配置凭证时**拒绝服务**而非降级冒充 |

### 1.3 设计原则（贯穿全文的硬约束）

1. **事实优先**：任何建议必须能回溯到库中的行（预测→`forecast_task_id`，补货→快照 `input_hash`，客服回答→`fact_check`）。
2. **人工闸门**：审批、合规放行、消息发送三个动作不可自动化跳过。
3. **凭证即合规**：PO 与发货两个节点必须有对象存储凭证。
4. **降级可见、缺失即拒**：未配置的能力返回明确拒绝或显式降级标记，绝不静默用演示数据顶替。
5. **组织隔离**：所有读写强制 `org_id`，跨组织一律 404。

---

## 2. 用户与权限

角色与权限码详见 `05-信息架构与权限矩阵.md`。此处只约定**权限行为**：

| 规则 | 表现 |
| --- | --- |
| 无权限访问页面 | 前端路由守卫重定向到 `/`；后端返回 **403** + 明确文案 |
| 未登录 | 跳转 `/login`，登录后回跳原地址 |
| 跨组织访问对象 | 一律 **404**（不泄露存在性） |
| 角色变更 | 立即生效（token 校验时加载权限），无需重新登录 |
| 审批职责分离 | 提交人调用审批接口 → **403 `SEGREGATION_OF_DUTY`** |

---

## 3. 信息架构与导航

### 3.1 一级导航（分组）

```
工作台          经营总览
M1 智能客服     客服工作台 · 商品知识库 · 售后工单与统计
M2 智能 BI      驾驶舱列表 · 驾驶舱设计器 · 大屏展示
M3 智能问数     智能问数 · 查询追踪
M4 商品选品     选品分析
M5 销量预测     销量预测 · 模型管理 · 预测结果与评估 · 回测与多模型对比 · 预测引擎
M6 智能补货     补货总览 · 发起补货 · 补货计划 · 智能补货引擎 · 审批中心 · 采购履约
M7 内容创作     内容创作 · 素材库 · ComfyUI 工作流 · 合规与人工审核
基础数据        供应商与产能 · 仓库管理 · SKU 管理 · 商品与 SKU · 订单 · 库存
系统管理        任务中心 · Agent 与 Skills · Agent 运行记录 · RAG 知识库 · 文件与对象存储 · 用户管理 · 角色权限 · 审计日志 · 服务状态
```

### 3.2 全局框架（每页一致）

- **左侧栏**：分组折叠导航，按权限过滤；当前项高亮。
- **顶栏**：面包屑（分组 / 页面名）、组织名、环境徽标（`MOCK` / `生产`）、用户菜单（改密 / 退出）。
- **内容区**：`页头（标题 + 一句话说明 + 主操作）` → `筛选条` → `主体（表格/图表/表单）` → `空态/错误态`。
- **提示条**：涉及演示数据或降级能力时，页面顶部固定显示 `AiNotice` 提示（不允许只写在文档里）。

---

## 4. 全局交互与规则

| 规则 | 约定 |
| --- | --- |
| 响应结构 | `{code, message, data, request_id}`；列表统一 `{items,total,page,page_size}`；字典/全量选择类接口返回裸数组 |
| 错误呈现 | 4xx/5xx 统一 toast + 表单内联提示；`request_id` 可复制用于排查 |
| 分页 | 默认 `page=1&page_size=20`，上限 100；超过上限按上限返回 |
| 幂等 | 写接口接受 `Idempotency-Key` 头或 `idempotency_key` 字段（补货计划/PO 已启用） |
| 时间 | 服务端存 UTC，展示按组织时区（演示为中国时区）；日期区间为左闭右闭自然日 |
| 金额/币种 | 金额保留 2 位小数并携带 `currency`；**禁止跨币种直接相加**，多币种分行展示 |
| 数字口径 | 销售额 = `SUM(orders.total_amount)`（按币种）；销量 = `SUM(order_items.quantity)`；毛利 = `Σ qty×(price−cost)`，**成本未知时不输出利润率**（`has_unknown_cost=true`） |
| 删除 | 业务主数据一律软删（`is_active=false`），历史引用保持可读 |
| 空态 | 必须给"为什么空 + 下一步做什么"（如"还没有预测任务 → 去发起"） |
| 加载 | 表格骨架屏；按钮触发的一次性操作展示 loading 并禁止重复点击 |
| 长任务 | 返回 `async:true` + 任务 id，前端轮询 `GET /api/v1/tasks/{id}`，展示进度与最终结果 |
| MOCK 标注 | 数据行 `data_source=MOCK`；能力级在页面顶部提示条 + `/health` 中 `is_mock` / `production_ready` |

---

## 5. 模块功能需求

> 每条 FR 均可在 `06-验收标准与测试对照.md` 找到 Given-When-Then 与实测证据。
> 接口路径省略前缀 `/api/v1`。

### 5.1 M0 公共底座

#### FR-M0-01 登录与账号
- **页面**：`/login`
- **功能**：用户名+密码登录；错误提示区分"账号或密码错误"与"账号已停用"；登录成功写审计与 `last_login_at`。
- **接口**：`POST /auth/login`、`POST /auth/refresh`、`POST /auth/logout`、`GET /auth/me`、`POST /auth/change-password`
- **规则**：密码 ≥ 8 位且含字母与数字；改密后旧 token 失效；连续失败计数（演示环境仅记录日志）。
- **异常**：401 凭证错误；423 账号停用（映射为 403 文案"账号已停用"）。

#### FR-M0-02 多组织隔离
- **功能**：所有列表/详情/写入强制 `org_id`；组织管理员只能看到本组织。
- **规则**：跨组织对象按 404 处理；BI/问数 SQL 由后端自动注入 `org_id` 条件，用户不可关闭。
- **验收要点**：`DEMO_ORG_2` 视角看不到 `DEMO_ORG` 的订单、文件、补货单。

#### FR-M0-03 角色与权限
- **页面**：`/system/users`、`/system/roles`
- **功能**：用户启停、角色分配、权限码字典查看；菜单按 `meta.perm` 过滤。
- **规则**：`SUPER_ADMIN` 拥有全部权限（含跨组织 `system:admin`）；`ORG_ADMIN` 除 `system:admin` 外全有；其他角色见 05 文档矩阵。

#### FR-M0-04 审计日志
- **页面**：`/system/audit`
- **功能**：按动作/资源/时间筛选；记录操作人、IP、`request_id`、前后差异摘要。
- **覆盖动作**：登录/登出/改密、创建/更新/删除、审批与状态流转、文件上传下载、问数 SQL、Agent 运行。

#### FR-M0-05 任务中心
- **页面**：`/system/tasks`
- **功能**：异步任务列表（预测、回测、聚合、批量生成）、状态（PENDING/RUNNING/SUCCESS/FAILED/CANCELLED）、进度、耗时、错误摘要；支持取消与重试。
- **规则**：任务状态落库，进程重启后仍可查；失败必须带可读原因。

#### FR-M0-06 文件与对象存储
- **页面**：`/system/storage`
- **功能**：上传（类型/大小校验、sha256）、列表、下载（预签名或引用 `storage/objects/{id}/content`）、删除、哈希回验、孤儿清理。
- **规则**：凭证类文件按对象引用存储（`evidence_url`），跨组织 404；未配置 MinIO 时**上传 503**，不落本地盘冒充。
- **接口**：`POST /storage/upload`、`GET /storage/objects`、`GET /storage/objects/{id}/verify`、`POST /storage/cleanup`

#### FR-M0-07 可观测性
- **页面**：`/system/service-status`
- **功能**：
  - `GET /health`：DB、Redis（含 `redis_backend` / `redis_is_fallback`）、LLM（`provider`/`is_configured`/`is_mock`/`available`/`effective_provider`）、向量库（`provider`/`requested_provider`/`production_ready`）。
  - `GET /ready`：DB 为唯一硬依赖（不可用 503）；附 `outbox{pending,done,dead_letter,last_processed_at}` 与 `worker{healthy,stale,seconds_since_last_drain,threshold_seconds}`。
  - `GET /service-status`：聚合 LLM / 向量库 / ComfyUI / Redis / DB / worker。
- **告警阈值**：`WORKER_STALE_SECONDS=120`（有积压且超时未消费 → `stale=true`）。

### 5.2 M1 智能客服

#### FR-M1-01 客服工作台
- **页面**：`/customer-service/console`
- **布局**：三栏 —— 会话列表（未读/平台/买家）｜消息流（含买家原文与翻译切换）｜右侧面板（订单卡片、SKU 事实、知识命中、AI 草稿）。
- **流程**：选中会话 → 输入/点"生成草稿" → 系统返回意图 + 知识命中 + 事实校验 → 人工编辑 → 点发送（需 `cs:message:send`）。
- **接口**：`GET /customer-service/conversations`、`POST /customer-service/messages`、`POST /customer-service/draft`、`POST /customer-service/translate`
- **规则**：
  - 草稿**不会自动发送**；发送动作必须人工触发，状态记为 `PENDING_CONFIRM → SENT`。
  - 回答中出现的订单号/SKU 必须回查数据库；`fact_check.mismatches` 非空时前端标黄并提示"需人工核实"。
- **异常**：未命中知识 → 返回"未检索到依据"并允许人工撰写；LLM 未配置 → **503 `LLM_NOT_CONFIGURED`**，页面提示去配置或切 mock。

#### FR-M1-02 商品知识库
- **页面**：`/customer-service/knowledge`
- **功能**：上传（PDF/DOCX/TXT/MD/CSV/HTML）、解析、切片（句界滑窗 600/80）、索引、下线、检索测试。
- **规则**：同正文 `content_hash` 幂等复用；解析失败 → `FAILED` + `chunk_count=0` + 422 明确原因；下线为软删并清向量。
- **边界**：扫描件/图片型 PDF 不支持（`UnsupportedDocument`）。

#### FR-M1-03 售后工单
- **页面**：`/customer-service/tickets`
- **功能**：创建工单（关联订单/会话）、分类、审批（退款/换货/补偿）、统计（按类型/状态/时长）。
- **规则**：金额类处理需 `cs:ticket:approve`；审批留痕含理由。

### 5.3 M2 智能 BI（驾驶舱）

| FR | 页面 | 要点 |
| --- | --- | --- |
| FR-M2-01 驾驶舱列表 | `/dashboards` | 卡片列表 + 缩略图 + 状态（草稿/已发布）+ 新建/复制 |
| FR-M2-02 设计器 | `/dashboards/:id/design` | 左组件库、中画布（栅格拖拽）、右配置（指标/维度/筛选/图表类型/标题） |
| FR-M2-03 发布与版本 | 同页 | 草稿与发布态隔离；发布生成版本快照，可回看历史 |
| FR-M2-04 大屏展示 | `/dashboards/:id/display` | 全屏、自适应、无操作栏；数据按刷新间隔重取 |

- **规则**：指标来自已定义指标字典（销售额/订单数/销量/毛利/库存/低库存 SKU），不允许自由 SQL；权限 `dashboard:manage` 才能编辑，`publish` 才能发布。

### 5.4 M3 智能问数

#### FR-M3-01 自然语言问数
- **页面**：`/bi/ask`
- **输入**：自然语言问题（示例问题一键填充）；可带时间范围。
- **输出**：`intent`、`sql`（可折叠展示）、`columns`、`rows`、`row_count`、`chart_suggestion`、`conclusion`（一句话，含数据依据）、`elapsed_ms`。
- **规则**：
  - 只读：`SELECT` only；未知表/危险函数/DML 一律拦截并返回 400 + 原因。
  - 自动注入 `org_id` 条件；强制 `LIMIT`（默认 ≤ 5000）。
  - 意图识别覆盖 8 类问法（销售汇总/排行/趋势/库存/低库存/毛利/订单明细/对比）；无法识别时返回"未理解"并给出建议问法，不编造 SQL。
  - 币种隔离：多币种结果分行 + 明确标注不可直接相加。
- **异常**：查询超时 → 504 + 建议缩小范围；空结果 → 明确"无匹配数据"而非空白表格。

#### FR-M3-02 SQL 追踪
- **页面**：`/bi/sql-logs`
- **功能**：记录提问、生成 SQL、耗时、行数、是否被拦截；支持按人/时间/关键词筛选。用于口径复核与安全审计。

### 5.5 M4 商品选品

#### FR-M4-01 选品打分
- **页面**：`/product-selection`
- **输入**：候选品（名称/类目/目标平台/预估售价与成本/供应商）。
- **打分维度与权重（可配置）**：需求潜力 30%、竞争强度 20%、利润空间 25%、供应稳定性 15%、合规风险 10%。
- **输出**：总分、分维度得分、`warnings`（缺失维度必须列出）、建议（推荐/观察/放弃）、依据说明。
- **规则**：缺失维度不得按 0 分静默计算（会误杀），必须在 `warnings` 披露并在界面标灰。
- **评审**：结论入库，可追溯谁在何时评审。

### 5.6 M5 销量预测引擎（预测模块①）

#### FR-M5-01 预测工作台
- **页面**：`/sales-forecast`
- **功能**：选择 SKU（可多选）/店铺/时间窗 → 发起预测任务 → 轮询进度 → 查看逐日预测曲线与汇总。
- **接口**：`POST /forecasts/tasks`（返回 `{task_id, async_task_id, async:true, status:"PENDING", poll}`）→ `GET /forecasts/tasks/{id}` → `GET /forecasts/results`
- **规则**：
  - 必须基于**真实日销量**（`sku_daily_sales`）；数据不足时明确提示所需最少天数。
  - 异步执行，可离开页面，任务中心可见。
- **异常**：无日销量数据 → 400 + "先同步订单并聚合"；任务失败 → 展示可读原因（如模型依赖缺失）。

#### FR-M5-02 模型管理与自动路由
- **页面**：`/sales-forecast/models`
- **内置模型**：`MA_7`、`MA_14`、`ES_03`、`CROSTON`；可选 `LGBM`、`PROPHET`（需安装依赖）。
- **路由**：按需求分类选择 —— 平滑→移动平均、趋势→指数平滑、间歇→Croston、新品→同类均值；周期性/异常值先做预处理。
- **规则**：依赖未安装时**显式报错**（如 `Prophet 未安装`），不得用均值冒充 Prophet 结果。
- **发布**：模型版本可发布（`publish`）以指定默认使用版本。

#### FR-M5-03 预测结果与评估
- **页面**：`/sales-forecast/runs`
- **功能**：逐日结果（点预测 + 上下界）、指标（WMAPE/MAE/RMSE/bias）、对比实际值。
- **规则**：指标必须来自回测或留出期计算，不得展示未计算的占位数字。

#### FR-M5-04 回测与多模型对比
- **页面**：`/sales-forecast/backtests`
- **功能**：同一数据窗口跑多模型 → 表格对比指标 → 高亮最优 → 可一键采用为默认路由。
- **规则**：比较必须同窗口同粒度；缺指标的模型留空并说明原因，不填 0。

#### FR-M5-05 预测引擎（说明页）
- **页面**：`/sales-forecast/engine`
- **功能**：展示算法链路（预处理→分类→路由→预测→区间→评估）、当前数据质量与数据源标记，供业务方理解"数字怎么来的"。

#### FR-M5-06 任务编排与接口契约（预测模块①边界）
- **功能**：一次预测 = 一条 `forecast_runs` + 一个 `async_task`；进度/取消/重试都在任务中心操作，结果落在 `forecast_evaluations`（SKU × 日 预测值 + 上下界）。
- **接口**：`POST /forecasts/tasks`、`GET /forecasts/tasks/{id}`、`GET /forecasts/results`、`GET /forecasts/backtests`、`GET /forecasts/evaluations`。
- **规则**：
  - 本模块**只负责"卖多少"**：不写库存、不生成采购单；补货侧对预测的消费见 FR-M6-00。
  - 同输入重跑必须可复现（`identical=true`）；模型产物只落对象存储并按哈希校验加载。
- **异常**：数据不足 → 400 并给出最少天数；模型依赖缺失 → 显式报错；跨组织 SKU → 404。

### 5.7 M6 补货预测与智能补货（预测模块②，核心模块）

#### FR-M6-00 补货预测链路（预测 → 库存参数 → 补货量）
- **定位**：把 M5 的预测区间翻译成"备多少"——本模块是**唯一**能改在途库存、生成采购单的地方。
- **链路**：M5 成功预测 → 需求区间（默认 P90 作为 `D_prot`）→ `SS = Z·σd·√L` → `ROP = D_lead + SS` → `S = D_prot + SS` → `Q = S − IP`（`IP = 在库 + 在途 − 锁定`）→ 7 类约束收敛 → 补货建议/采购计划。
- **规则**：
  - `SMART` 计划**必须**引用一条成功的预测 run；无可用预测 → **409 `FORECAST_REQUIRED`**，不得用均值或 0 硬算。
  - 普通计划用历史均值兜底时，必须写 `demand_source=AVG_FALLBACK` 并在 `warnings` 明示。
  - 每条建议需可解释：引用的 run、取的区间、被哪类约束调整过。
- **异常**：预测 run 失效/模型回滚 → 提示"依据过期、需重算"；跨组织预测引用 → 404。
#### FR-M6-01 补货总览
- **页面**：`/replenishment`
- **指标卡**：待审批数、执行中、本周 PO 金额、风险 SKU 数（预算超限/产能不足/临期）。
- **列表**：按状态/计划类型/风险筛选；行内展示覆盖率与风险标签。

#### FR-M6-02 发起补货（试算 + 建单）
- **页面**：`/replenishment/new`
- **流程**：
  1. 选 SKU（可批量）+ 店铺/仓 + 计划类型（`SMART` 智能 / `NORMAL` 普通）+ 预算上限；
  2. 点"预览计算" → 返回每个 SKU 的 `calculation`（IP、SS、ROP、S、Q、收敛过程、约束命中）；
  3. 调整（可选覆盖建议量，需填理由）→ 提交 → 状态 `READY_FOR_REVIEW`。
- **规则（硬约束）**：
  - `SMART` 必须引用**成功的**预测任务：`forecast_task_id` 无效或任务非 `SUCCESS` → **409 `FORECAST_REQUIRED`**。
  - 预测过旧 → `STALE_FORECAST` 告警（不阻断）；预测周期不足 → `HORIZON_SHORT` 告警。
  - `NORMAL` 计划必须带 `demand_source=AVG_FALLBACK` 与 `warnings`，界面显式标注"历史均值代理，非预测"。
  - 幂等：同一 `idempotency_key` 重复提交返回同一单，不重复建单。
- **异常**：无库存记录 → 提示先建库存；预算为 0/负 → 400；供应商缺失 → 告警但仍可生成（标记未绑定供应商）。

#### FR-M6-03 约束收敛（引擎可视化）
- **页面**：`/replenishment/planner`
- **功能**：单 SKU 深度试算，展示 7 类约束的**逐步收敛过程**与最终建议；可切换服务水平 Z 值、提前期、覆盖天数。
- **约束顺序（固定）**：① MOQ → ② 整箱倍数 → ③ 供应商月产能 − 在途 → ④ 预算（风险优先截断）→ ⑤ 仓位容量 → ⑥ 保质期（`mean_daily×shelf_life×0.85`）→ ⑦ 调拨建议（只给参考，不生成调拨单）。
- **规则**：任一约束触发都必须写进 `calculation.constraints` 并说明影响量，界面按顺序展示，不允许只给最终数字。

#### FR-M6-04 审批中心
- **页面**：`/replenishment/approval`
- **流程**：待审批列表 → 详情（明细 + 风险 + 快照）→ 通过/驳回（驳回必填理由）→ 通知。
- **规则**：
  - **提交人不得审批自己的单**：403 `SEGREGATION_OF_DUTY`。
  - 审批后状态 `APPROVED` / `REJECTED`；驳回可退回 `DRAFT` 修改重提。
  - 审批动作写 `replenishment_approvals` + 审计日志。

#### FR-M6-05 采购履约（状态流转）
- **页面**：`/replenishment/fulfillment`
- **状态机（8 态）**：

```mermaid
stateDiagram-v2
    [*] --> DRAFT
    DRAFT --> READY_FOR_REVIEW: 提交
    READY_FOR_REVIEW --> APPROVED: 审批通过(他人)
    READY_FOR_REVIEW --> REJECTED: 驳回
    REJECTED --> DRAFT: 修改重提
    APPROVED --> EXECUTING: 开始执行
    EXECUTING --> PURCHASE_ORDERED: 下 PO（凭证必填）
    PURCHASE_ORDERED --> INSPECTED: 验货
    INSPECTED --> SHIPPED: 发货（凭证必填）
    SHIPPED --> [*]
```

| 流转 | 前置条件 | 系统动作 |
| --- | --- | --- |
| `APPROVED → EXECUTING` | 状态合法 | 记录开始时间 |
| `EXECUTING → PURCHASE_ORDERED` | **必须带 `evidence_url`** | 生成 PO 记录（`po_no`）→ **`in_transit += Q`** → 写 `InventoryTransaction(INBOUND)` → 落阶段快照 |
| `PURCHASE_ORDERED → INSPECTED` | 状态合法 | 记录验货结论 |
| `INSPECTED → SHIPPED` | **必须带 `evidence_url`** + `tracking_no`/`carrier` | 落阶段快照 |

- **非法流转**（如 `APPROVED → SHIPPED`）→ **400 `INVALID_TRANSITION`**；缺凭证 → **400 `EVIDENCE_REQUIRED`**。
- **可复现校验**：`GET /replenishments/tasks/{id}/verify-reproducible` 用同输入重算，返回 `identical=true/false` 与差异字段。

#### FR-M6-06 快照与追溯
- 每次状态流转写 `replenishment_snapshots`（`stage`、`input_hash`、`service_level`、`created_at`）。
- 详情页以时间线展示快照链，点击可查看当时输入摘要；对外解释"这个建议当时是怎么算的"。

### 5.8 M7 商品内容创作

| FR | 页面 | 要点 | 关键规则 |
| --- | --- | --- | --- |
| FR-M7-01 Listing 生成 | `/content-generation` | 输入商品/SKU/平台/语言 → 标题、五点描述、长描述、关键词 | 输出带 `generation_params`（模型、语言、平台、`mode`） |
| FR-M7-02 卖点/关键词/提示词 | 同页 | 卖点提炼、关键词组、图片提示词 | 素材与结果入库可复用 |
| FR-M7-03 图片生成 | 同页 | 调 ComfyUI 出图 | **未配置时生成真实 PNG 占位图并明确标注 PLACEHOLDER**，不谎称 AI 成图 |
| FR-M7-04 视频生成 | 同页 | — | **`NOT_CONFIGURED`**（不生成假视频） |
| FR-M7-05 素材库 | `/content-generation/assets` | 图片/文案/文件归档、预览、下载 | 与对象存储打通，哈希可验 |
| FR-M7-06 工作流 | `/content-generation/workflows` | ComfyUI 工作流登记与参数 | 未配置时只做登记，不伪造执行 |
| FR-M7-07 合规与审核 | `/content-generation/reviews` | 合规校验结果 + 人工放行/驳回（理由必填） | 审核动作留痕；未放行内容不得标记为"可发布" |

### 5.9 基础数据

| FR | 页面 | 功能 | 规则 |
| --- | --- | --- | --- |
| FR-BD-01 商品与 SKU | `/commerce/products`、`/commerce/skus` | 商品 CRUD（含 SKU 生成）、SKU 列表与筛选（平台/店铺/类目/状态） | 软删；SKU 编码唯一 |
| FR-BD-02 订单 | `/commerce/orders` | 分页查询、明细、按平台/状态/时间筛选 | 只读为主（手工建单用于补录） |
| FR-BD-03 库存 | `/commerce/inventory` | 在库/在途/已承诺/安全库存、低库存过滤 | 在途由 PO 回写，不允许手工随意改（走库存流水） |
| FR-BD-04 供应商与产能 | `/supply/suppliers` | 供应商档案、MOQ、交期、月产能、覆盖 SKU | 产能参与补货约束③ |
| FR-BD-05 仓库 | `/supply/warehouses` | 仓库档案、默认仓、容量 | 容量参与约束⑤ |

### 5.10 系统管理（Agent 与知识）

| FR | 页面 | 功能 |
| --- | --- | --- |
| FR-SYS-01 Agent 与 Skills | `/system/agents` | 7 个 Agent 的能力、权限码、Skill 清单、图版本；26 个 Skill 说明 |
| FR-SYS-02 Agent 运行记录 | `/system/agent-runs` | 运单号 `AR{YYYYMMDD}-{seq}`、状态、消息、Skill 执行明细、耗时、失败原因 |
| FR-SYS-03 RAG 知识库 | `/system/knowledge-bases` | 知识库/文档/切片/向量统计，`production_ready` 标注 |

---

## 6. 数据模型概览（86 表，按域）

| 域 | 代表表 | 说明 |
| --- | --- | --- |
| 组织与权限 | `organizations`、`users`、`roles`、`permissions`、`user_roles`、`audit_logs` | 多组织 + RBAC + 审计 |
| 商品与订单 | `products`、`product_skus`、`orders`、`order_items`、`platforms`、`stores` | 主数据与交易 |
| 库存与供给 | `inventory_positions`、`inventory_transactions`、`warehouses`、`suppliers`、`supplier_skus` | 库存流水驱动 |
| 日销量与质量 | `sku_daily_sales`、`order_sync_logs` | 聚合结果 + 数据质量标记 |
| 预测 | `forecast_tasks`、`forecast_results`、`forecast_model_versions`、`forecast_backtest_runs`、`forecast_features` | 任务/结果/模型/回测 |
| 补货 | `replenishment_tasks`、`replenishment_items`、`replenishment_approvals`、`replenishment_snapshots`、`replenishment_rules`、`replenishment_cost_cards`、`purchase_orders` | 含状态机与快照 |
| BI / 问数 | `dashboards`、`dashboard_versions`、`bi_query_logs`、`metrics` | 指标口径入库 |
| 客服与知识 | `cs_conversations`、`cs_messages`、`cs_tickets`、`knowledge_base(s)`、`knowledge_documents`、`knowledge_chunks`、`vector_embeddings` | RAG 链路 |
| 内容 | `content_tasks`、`content_assets`、`content_reviews`、`content_workflows` | 含审核留痕 |
| 平台能力 | `async_tasks`、`storage_objects`、`storage_upload_tasks`、`storage_access_logs`、`outbox_events`、`outbox_dead_letters`、`agent_runs`、`agent_messages`、`skill_executions`、`connectors` | 任务/存储/事件/Agent 运行时 |

> 详细 ER 见 `docs/数据模型关系.md`；表结构以 Alembic 迁移为准（与 ORM 零漂移，部署校验第 34 项覆盖）。

---

## 7. 关键状态机汇总

| 对象 | 状态 | 说明 |
| --- | --- | --- |
| 补货任务 | `DRAFT → READY_FOR_REVIEW → APPROVED｜REJECTED → EXECUTING → PURCHASE_ORDERED → INSPECTED → SHIPPED` | 见 FR-M6-05 |
| 预测任务 | `PENDING → RUNNING → SUCCESS｜FAILED` | 失败带可读原因 |
| 异步任务 | `PENDING → RUNNING → SUCCESS｜FAILED｜CANCELLED` | 任务中心统一展示 |
| 客服会话消息 | `PENDING_CONFIRM → SENT → DELIVERED｜UNKNOWN` | 发送状态未知时标 `UNKNOWN`，不伪造"已送达" |
| 售后工单 | `OPEN → PROCESSING → RESOLVED｜REJECTED` | 金额类需审批 |
| 内容审核 | `DRAFT → PENDING_REVIEW → APPROVED｜REJECTED` | 驳回必填理由 |
| PO | `ISSUED → CONFIRMED｜CANCELLED` | 由补货状态流转驱动 |
| Outbox 事件 | `PENDING → DONE｜RETRYING → DEAD_LETTER` | 有重试退避与死信表 |

---

## 8. 错误码与提示规范

| 场景 | code | message 示例 |
| --- | --- | --- |
| 参数校验 | 422 | `参数校验失败: ...` |
| 未登录/过期 | 401 | `凭证无效或已过期` |
| 无权限 | 403 | `缺少权限: replenishment:approve` |
| 职责分离 | 403 | `SEGREGATION_OF_DUTY: 提交人不得审批自己的补货单` |
| 对象不存在/跨组织 | 404 | `补货单不存在` |
| 状态非法 | 400 | `INVALID_TRANSITION: APPROVED → SHIPPED 不允许` |
| 缺凭证 | 400 | `EVIDENCE_REQUIRED: 进入 PURCHASE_ORDERED 必须提供凭证（对象存储引用）` |
| 缺预测 | 409 | `FORECAST_REQUIRED: 智能补货必须引用成功的预测任务` |
| LLM 未配置 | 503 | `LLM_NOT_CONFIGURED: LLM_PROVIDER=openai 但未提供 LLM_API_KEY…` |
| 存储不可用 | 503 | 适配器原文（不静默落本地） |
| 查询超时 | 504 | `查询超时，请缩小时间范围或减少维度` |
| 服务端异常 | 500 | `服务内部错误，请把 request_id 反馈给管理员` |

---

## 9. 非功能需求与可观测性

| 项 | 要求 | 落地 |
| --- | --- | --- |
| 请求追踪 | 每个请求有 `request_id`，响应头 `X-Request-ID` 与错误体一致 | `RequestContextMiddleware` |
| 探针 | 存活 `/health`、就绪 `/ready`（DB 硬依赖） | 容器 `HEALTHCHECK` 打 `/health` |
| 依赖降级 | 可见且可告警 | `redis_backend`、`llm.is_mock`、`vector_store.production_ready`、`worker.stale` |
| 事件可靠 | 改库与发事件同事务；失败重试 + 死信 | Outbox + worker（`/ready` 报积压） |
| 迁移 | 单一 head、可回滚、DDL 与 ORM 一致 | `python scripts/validate_deploy.py` |
| 备份 | DB + 附件 + 校验和 + 迁移版本清单 | `backend/scripts/backup.sh` |

---

## 10. 版本与后续规划

| 版本 | 内容 | 状态 |
| --- | --- | --- |
| v1.0 | M0–M7 全量、86 表、164 接口、45 路由；MOCK 三层标注；补货全状态机 + 凭证 + 快照可复现 | ✅ 已交付（pytest 213 / 冒烟 174 / UI 46 / 部署校验 34） |
| v1.1（当前） | 系统管理补齐：用户角色分配 / 权限分配 / 组织机构 / 菜单 / 指标管理 / 指标数据 / 模拟应用系统（外部接入）；接口 169 路径、路由 50 记录 / 48 页 | ✅ 已交付（pytest 221 / UI 46 / 新增 8 条管理接口测试） |
| v1.1（建议） | Milvus 适配器落地（B15）；真实 embedding；Redis 集群；worker 多副本（B26） | 计划 |
| v1.2（建议） | 供应商门户（O4）；PO 自动下单（O1）；OCR 入库（O5） | 待业务确认 |
| v1.3（建议） | 移动端与虚拟滚动（B21/B22）；千万级数据分区（B9） | 计划 |

---

## 11. 附录

### 11.1 演示账号（演示数据）

| 账号 | 密码 | 角色 |
| --- | --- | --- |
| `admin` | `admin123456` | 超级管理员 |
| `orgadmin` | `orgadmin123` | 组织管理员 |
| `operator` | `operator123` | 运营人员 |
| `cs_agent` | `cs_agent123` | 客服人员 |
| `analyst` | `analyst123` | 数据分析人员 |
| `purchaser` | `purchaser123` | 采购人员 |
| `viewer` | `viewer123` | 只读人员 |

### 11.2 Agent 清单（7）

| Agent | 名称 | Skill 数 | 所需权限 |
| --- | --- | --- | --- |
| `customer_service` | 智能客服 Agent | 6 | `agent:customer_service` |
| `dashboard` | 智能 BI 驾驶舱设计 Agent | 2 | `agent:dashboard` |
| `bi` | 智能问数 Agent | 5 | `agent:bi` |
| `selection` | 商品选品分析 Agent | 2 | `agent:selection` |
| `forecast` | 销量预测 Agent | 2 | `agent:forecast` |
| `replenishment` | 智能补货 Agent | 3 | `agent:replenishment` |
| `content` | 商品内容创作 Agent | 5 | `agent:content` |

### 11.3 MOCK 边界一览

| 能力 | 现状 | 判定位置 |
| --- | --- | --- |
| 业务数据 | 真实落库，示例数据标 `data_source=MOCK` | 记录字段 |
| LLM | `mock-deterministic-v1`（确定性模板），`is_mock=true` | `/health.llm` |
| Embedding / 向量 | `local-hash-256` 本地哈希向量，`production_ready=false` | `/health.vector_store` |
| 对象存储 | 生产用 MinIO 适配器；自动化测试用 `test_stub` 替身；不可达时上传 503 | `/storage/status` |
| 图片/视频生成 | 占位 PNG（明确标注）/ `NOT_CONFIGURED` | `generation_params.mode` |
| 平台消息 | 邮件中转，非站内收件箱；发送状态可 `UNKNOWN` | 会话 `channel` 字段 |
