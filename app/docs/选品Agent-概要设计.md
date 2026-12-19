# 选品 Agent 概要设计

> 最新代码核查更正：本文是选品工作台与研究评分的历史设计，适用迁移版本和部分范围声明已过时。当前研究评分通过 `selection.analyze` 单技能 LangGraph 流程执行，并未实现 Supervisor、多专家并行或可恢复的图中断审批；选品工作台业务直连不必经过 Agent 图。数据中心现已提供公开页面采集脚本，但采集价格不会自动变成选品销量事实；Amazon 访问失败不得造数。请以代码和新版《商品选品分析 Agent》五份 Word 文档为准。


> 适用版本：`backend` 主线（迁移 head `b8e4d3f1c7a2`）· 文档日期 2026-11-19
> 阅读对象：后端/前端开发、测试、运维、业务方评审
> 本文只写**设计决策与边界**，不写接口字段级细节（那是《接口文档》的事），也不重复需求原文（那是《需求实现-选品阶段》的事）。
> 本文所有图由 `backend/scripts/gen_selection_design_figs.py` 生成，产物在 `docs/attachments/`；改图请改脚本后重跑，不要手改图片。

---

## 1. 文档信息

| 项 | 内容 |
| --- | --- |
| 文档名称 | 选品 Agent 概要设计 |
| 版本 | v1.0 |
| 日期 | 2026-11-19 |
| 作者 | 研发（后端 + 前端） |
| 状态 | 已实现并通过验收（详见 §13 与《测试报告》§23） |
| 关联文档 | 《需求实现-选品阶段》《需求实现-动态经营环境与选品策略》《D1-D7-实现说明》《数据存储划分与数据同步》《接口文档》《部署文档》《测试用例》《测试报告》 |
| 代码位置 | `backend/app/agents/product_selection/`、`backend/app/services/selection_service.py`、`backend/app/api/v1/product_selection.py`、`frontend/src/views/product-selection/` |
| 图示目录 | `docs/attachments/选品Agent-图1~图6*.png`（本文件内以相对路径引用） |
| 术语 | **三区**＝候选 CANDIDATE / 待确认 PENDING / 已排除 EXCLUDED；**缺项**＝测算必需输入缺失；**线索级风险**＝检索到疑似但未定论 |

### 1.1 本次概设要回答的四个问题

1. 选品这件事，哪些必须由**规则和公式**决定，哪些可以交给 AI？（§4.2）
2. 一个商品从"看到"到"决定试款"，中间每一步的**状态机与留痕**怎么设计？（§5.5、§7.3）
3. 数据在**双库（MySQL 业务 + PG 分析）**里怎么落，跨库怎么保证一致？（§7）
4. 数据缺失、外部服务不可用、模型依赖没装时，系统怎么**诚实地失败**？（§11）

---

## 2. 背景与目标

### 2.1 背景

跨境电商选品的真实痛点是**信息不全还要做决定**：卖家拿到的是平台前台数据（销量、评分、评论数）、1688 货源报价、物流报价、平台费率、汇率、商标专利检索结果，
每一份都可能缺、可能过期、可能口径不一致。传统工具的做法是"缺就填默认值"，于是算出一个人人爱看的利润率，
等到真正发货才发现亏钱——**假结论比没有结论更贵**。

本项目已经有订单、库存、预测、补货、成本与风险的完整链路，选品处在链路最前端：它决定"要不要进这个 SKU"，
下游的预测与补货只对已选中的 SKU 有意义。因此选品 Agent 的核心不是"更聪明的推荐算法"，
而是**一套能说清楚"凭什么选、缺什么、谁决定的"的作业系统**。

### 2.2 目标

| 编号 | 目标 | 判定方式（可验收） |
| --- | --- | --- |
| G1 | 每个候选商品都能看到**为什么**在三个区之一：证据、成本结构、风险结论 | `GET /product-selection/items/{id}` 返回 `bucket` + `uncertainty_reason` / `exclude_reason` |
| G2 | 缺项**不允许**被默认值抹平，必须变成"缺什么、补什么"的待确认项 | 测算缺 `unit_cost` 时 `passes_threshold=null`，并新增 `COST_UNVERIFIED` 提问 |
| G3 | 每个决定都可追溯：谁、何时、依据哪一版成本模型、当时还有几个未决问题 | `selection_decisions.context` 落 `cost_model_id` / `margin` / `open_questions` |
| G4 | 规则或价格变了，只做**新一次复查**，不改写历史结论 | `recheck` 只新增提问与说明，历史 `selection_cost_models` 不变 |
| G5 | 金额计算零尾差，跨库对账差异必须为 0 | 金额列 `DECIMAL/NUMERIC`；`sync_analytics --reconcile` 返回码 0 |
| G6 | 数据/服务缺失时接口**显式标注**，不伪装可用 | `is_mock` / `NOT_CONFIGURED` / `MODEL_UNAVAILABLE` / `degraded` 字段 |

### 2.3 非目标（明确不做）

- **不做自动下单/自动采购**：选品只产出决策与依据，采购动作在补货与采购模块，需另一道审批。
- **不做平台数据爬虫的合规承诺**：采集来源以"用户提供 + 可核实链接"为主，抓取合规由运营侧负责（§12.1 风险 R-3）。
- **不做 AI 直接给最终决策**：LLM 只做文本提取、摘要与话术，**不打分、不定价、不下结论**。
- **不做跨库两阶段提交**：跨库一致性靠 Outbox + 对账（§7.4），不引入 XA。

---

## 3. 需求概述与约束

### 3.1 功能需求（按作业顺序）

| # | 需求 | 关键点 |
| --- | --- | --- |
| FR-1 | 选品扫描任务 | 按市场/类目/门槛建任务，记录漏斗（扫描→初筛→核价→测算→复查） |
| FR-2 | 商品进入商品库 | 记录 ASIN/链接、售价、发货模式、采集快照（按日去重） |
| FR-3 | 货源与核价 | 多货源比价，标记"核实价 / 未核实报价 / 规格不符" |
| FR-4 | 利润测算 | FBM/FBA 两套必需项，缺项逐条提问；产出净利率与是否达标 |
| FR-5 | 风险检索 | 商标/专利/合规检查，结论分 `RISK` / `CLEAR` / `UNKNOWN`，附证据 |
| FR-6 | 三区归类 | 由缺项、利润率、风险三类事实**机械推导**，不允许人工直接改桶 |
| FR-7 | 决策留痕 | `TRY` / `ABANDON` / `RESTORE` / `HOLD` 四值，前两者必须填理由 |
| FR-8 | 待确认闭环 | 12 类提问码，答复后重新校验；可搁置但不可静默丢弃 |
| FR-9 | 复查 | 价格/规则变化触发新一次判断，历史不改写 |
| FR-10 | 经营环境联动 | 政策/行情事件 → 参数变更请求 → 重算受影响商品（§5.6） |

### 3.2 约束

| 类型 | 约束 | 来源 |
| --- | --- | --- |
| 数据约束 | 金额列一律定点数（MySQL `DECIMAL(18,2/4/6/8)`、PG `NUMERIC`）；计算入口统一 `float()` | 财务红线 + 迁移 `a7f3c2d9e6b1` / `b8e4d3f1c7a2` |
| 事务约束 | 选品写操作全部在 MySQL 单库单事务内完成；跨库只读分析数据 | 双库设计（无 2PC） |
| 一致性约束 | 跨库数据只能经 Outbox → `sync_analytics` → 对账；对账差异 ≠ 0 视为故障 | 《数据存储划分与数据同步》 |
| 权限约束 | 查看 `product:view`；写操作 `selection:manage`；评审 `selection:review` | `app/api/v1/product_selection.py` |
| 多租户约束 | 所有查询强制 `org_id` 过滤；跨组织数据不可见 | `OrgBase` + 服务层显式过滤 |
| 可解释约束 | 每个结论必须能回答"输入是什么、规则版本是什么" | §7.3 版本化设计 |
| 性能约束 | 单商品测算 < 300 ms；列表分页 < 500 ms（本地实测同量级） | 实测见 §10.1 |
| 依赖约束 | 运行期不得静默降级；缺依赖报 `DEPENDENCY_MISSING` | §11.2 |

### 3.3 角色与权限

| 角色 | 能做什么 | 不能做什么 |
| --- | --- | --- |
| 选品运营（`selection:manage`） | 建任务、补数据、核价、发起测算、提风险检索 | 不能自己批准自己的决策（评审需 `selection:review`） |
| 选品负责人（`selection:review`） | 复核待确认项、做最终决策 | 不能改历史决策记录（只能新增复查） |
| 普通查看（`product:view`） | 看三区、看证据与测算明细 | 不能写 |
| 平台运维（`system:admin`） | 参数阈值、汇率、规则版本维护 | 不能代业务下决策（会留 operator 记录） |

---

## 4. 总体架构

![图 1 总体架构](attachments/选品Agent-图1-总体架构.png)

**图 1 读法（无图环境看这里）**：自上而下六层——

1. **接入层**：Vue3 三页（选品分析 / 选品工作台 / 动态经营环境）→ REST API（选品 26 个端点 + 环境 29 个端点）→ Agent 运行时（`/agents/{id}/runs`）→ 任务中心（异步任务）。
2. **应用编排层**：`SelectionService`（工作台事务与状态机）、`ProductSelectionAgent`（研究档案与打分）、`EnvAgent / PolicyAgent`（政策行情结构化）。**事务边界只在这一层**。
3. **确定性算法层**：`pricing.compute_cost`（成本分项）、`calculators`（利润与打分）、`strategy`（情景与蒙特卡洛）、env/policy 规则集。**纯函数，不碰数据库与网络**，因此可以单测穷举。
4. **AI 与基础能力**：LLM（MOCK / OpenAI 兼容）、RAG 知识库、汇率服务、对象存储。**缺配置必须显式报未配置**。
5. **数据层**：MySQL 业务主库（选品 14 张表 + 环境/D1–D7 配置）、PG 分析库（销量宽表与预测）、Redis/MinIO/Milvus。
6. **跨层约束条**：金额定点数、`float()` 收口、显式状态。这三条任何一层都不得违反。

### 4.1 分层原则

| 原则 | 具体做法 | 为什么 |
| --- | --- | --- |
| 依赖单向 | 接入 → 编排 → 算法 → 数据，禁止反向依赖 | 算法层可脱离 Web/DB 单测（`tests/test_selection_pricing.py` 11 项） |
| 决策可复算 | 同输入 → 同输出（除蒙特卡洛随机种子） | 争议时能"回到当时的输入"重算 |
| AI 与规则分离 | AI 输出**只是字段填值**，结论由规则算出 | 避免"模型今天心情不好"影响商业决策 |
| 事务单点 | 只有编排层开事务 | 跨库无法 2PC，事务必须收敛在单库 |

### 4.2 AI 与规则的边界（最重要的一张表）

| 环节 | 谁做 | 说明 |
| --- | --- | --- |
| 标题/描述 → 类目、材质、规格抽取 | **AI** | 允许错，错了进 PENDING 让人看一眼 |
| 政策文本 → 事件（关税/费率变化） | **AI 提取 + 规则定级** | 提取出 `%`、国家、品类；可信度由六维规则算，不由模型自评 |
| 利润测算、达标判定、三区归类 | **规则（纯函数）** | 输入缺一项就不给结论 |
| 风险检索结论 | **人工 + 证据留存** | AI 可给候选线索，但 `conclusion` 必须人填或明确 `UNKNOWN` |
| 决策 | **人** | 系统只做一致性守卫（未决问题、利润未达标时禁止 `TRY`） |

---

## 5. 模块划分与职责

![图 2 模块划分](attachments/选品Agent-图2-模块划分.png)

| 模块 | 代码位置 | 职责 | 边界（不做什么） | 测试载体 |
| --- | --- | --- | --- | --- |
| M1 接入 | `api/v1/product_selection.py`、`api/v1/env_dynamics.py` | 鉴权、参数校验、错误码、双库归属 | 不写业务规则 | `smoke_test.py`、`verify_selection.py` |
| M2 任务编排 | `SelectionService.create_run / list_items / workspace_overview` | 扫描任务、商品库、漏斗、快照 | 不算成本 | `verify_selection.py`（32 项） |
| M3 归档与评分 | `agents/product_selection/service.py`、`calculators.py` | 研究档案、数据源、周事实、加权打分 | 不下最终决策 | `pytest tests/test_selection_pricing.py` |
| M4 货源与核价 | `SelectionService.add_offer / select_offer` | 多货源比价、规格一致性、核实价标记 | 不承诺价格长期有效 | `verify_selection.py`、UI 核价页 |
| M5 利润测算 | `pricing.compute_cost`、`SelectionCostModel` | FBM/FBA 分项、缺项、利润率、达标 | 不猜缺失成本 | `pytest` 11 项、UI 测算抽屉 |
| M6 风险检索 | `SelectionService.add_risk_check` | 商标/专利/合规记录与证据 | 不替人下"侵权"结论 | `verify_selection.py`、UI 风险卡 |
| M7 三区状态机 | `_refresh_state / decide / recheck` | 机械推导三区、决策守卫、复查 | 不允许人工直接改桶 | `verify_selection.py`、`pytest` |
| M8 环境与政策 | `EnvAgent`、`PolicyAgent`、`EnvCenter.vue` | 文本→事件、六维可信度、适用性、变更请求、重算 | 不自动改业务参数（需审批） | `verify_env_dynamics.py`（32 项） |

### 5.1 M5 利润测算：必需项清单

| 模式 | 必需输入 | 说明 |
| --- | --- | --- |
| FBM | 售价、汇率、拿货价、头程、尾程、平台费率、广告计划 | 尾程必填（自发货） |
| FBA | 售价、汇率、拿货价、头程、FBA 配送费、仓储分摊、平台费率、广告计划 | 无尾程 |

- 广告计划三态：`NONE`（明确不投=0）、`RESERVE_10PCT`（按售价 10% 预留）、缺失/未知 → **视为缺项**。
- 缺任一项：`total_cost=null`、`margin=null`、`passes_threshold=null`，并逐条生成待确认提问（`COST_UNVERIFIED` / `RATE_MISSING` / `AD_PLAN_UNKNOWN` / `PLATFORM_FEE_UNKNOWN` / `RULE_AMBIGUOUS`）。
- 计算口径：成本币种项统一按汇率换算到售价币种后再相加；**不接受跨币种直接相加**。

### 5.2 M7 三区归类的机械规则（与代码一一对应）

```
若 missing_inputs 非空                     → PENDING（原因：测算存在缺项：xxx）
否则若 passes_threshold is False            → EXCLUDED（exclude_code=LOW_MARGIN，理由含净利率/门槛/模式/售价）
否则若 存在 RISK 或存在 UNKNOWN/未做风险检查 → PENDING（原因：风险线索需人工复核 / 尚未完成商标专利检查）
否则                                        → CANDIDATE（stage=REVIEW）
```

> 这条规则的实现只有一处：`SelectionService._refresh_state()`。UI 不重复判断，避免"页面显示候选、库里是待确认"。

### 5.3 决策守卫（`decide`）

| 决策 | 前置校验 | 结果 |
| --- | --- | --- |
| `TRY` | 必须填理由；**未决提问数必须为 0**；最近一次测算 `passes_threshold` 必须为 True | 桶 → CANDIDATE，stage → DECIDED |
| `ABANDON` | 必须填理由 | 桶 → EXCLUDED，`exclude_code=MANUAL` |
| `RESTORE` | 无（恢复必须重新验） | 桶 → PENDING，并自动提一条"恢复复查"提问 |
| `HOLD` | 无 | 保持原桶，仅留痕 |

### 5.4 复查（`recheck`）

- 用**最近一次有完整成本的模型** + 新售价做粗算，不产生新的成本记录；
- 粗算达标 → 提 `COST_UNVERIFIED` 提问并置 PENDING（"粗算达标，需核实当前货源价"）；
- 粗算未达标 → 只写说明，**原结论与桶不变**；
- 历史 `selection_cost_models` / `selection_decisions` 一行不改。

### 5.5 状态机全景

```
CRAWLED → FILTERED → AI_SCREENED → SOURCING → PROFIT → RISK → REVIEW → DECIDED
                                   │          │        │
                                   └─ 任一阶段发现缺项/不确定 ─┐
                                                              ▼
                                            桶：PENDING（提问 OPEN）
                                                              │ 答复 ANSWERED/WAIVED
                                                              ▼
                                        重新校验 → CANDIDATE / EXCLUDED / 仍 PENDING
```

![图 3 主流程](attachments/选品Agent-图3-主流程.png)

> 图 3 把状态机与「八阶段流水线 + 三区归类 + 验收口径」画在同一张图上：
> 上半是三区（CANDIDATE / PENDING / EXCLUDED）的进出条件，下半是八阶段推进与阻断点。
> 归类规则只有一处实现（`selection_service._refresh_state`），改规则时图与代码一起改。

### 5.6 M8 环境与政策（与选品的接口）

- **输入**：政策/行情/供应商报价文本（人工录入或来源抓取）。
- **提取**：`EnvAgent.extract_events` 把句子拆成结构化事件（类型、国家、品类、幅度、生效日）。
- **定级**：`PolicyAgent.credibility_6d` 按来源层级、交叉验证、字段完整度、时效、官方性、一致性六维打分，**不由模型自评**。
- **影响**：`applicability()` 判断事件是否适用于某商品 → 生成"参数变更请求"→ 审批后生效 → 触发受影响商品重算（`recalc_tasks`）。
- **与选品的耦合点**：参数（关税、费率、汇率）变更后，选品的成本模型必须重算，因此每次测算都记录 `rules` 版本，重算时可比对"用的是哪一版"。

---

## 6. 技术选型

| 层面 | 选择 | 理由 | 被否方案 |
| --- | --- | --- | --- |
| 语言/框架 | Python 3.11+ / FastAPI | 与既有六大 Agent 一致；OpenAPI 自动生成便于前端联调 | Django（重量级，异步弱） |
| ORM/事务 | SQLAlchemy 2.0 + 显式 Session | 支持双库路由（`RoutingSession`）；写操作集中在服务层 | 原生 SQL 拼装（易漏 org 过滤） |
| 业务库 | MySQL 8（MariaDB 11 亦验证） | 交易型强一致、运维成熟；DECIMAL 精度足 | 全 PG（与既有分析库混用会让写频繁的选品域争抢分析资源） |
| 分析库 | PostgreSQL 17 | 宽表与窗口函数、向量扩展生态 | — |
| 金额类型 | `DECIMAL(18,2/4/6/8)` + 计算层 `float()` | 存储零尾差、分析层性能可接受 | 全链路 Decimal（跨库 JSON 序列化会 500，已实测） |
| 打分/测算 | 纯函数（numpy-free，python 标准库） | 可单测穷举、可复算、无隐藏状态 | 引入 sklearn（对 8 个维度的加权评分是过度设计） |
| 情景与蒙特卡洛 | `strategy.simulate` / `monte_carlo`（固定种子） | 结论可复现；400 次迭代足够支撑区间判断 | 大规模仿真（选品阶段不需要） |
| AI | LLM 适配器（MOCK / OpenAI 兼容）可切换 | 无 key 时可跑通全流程并如实标注 | 绑定单一供应商（锁死成本） |
| 检索 | RAG（本地哈希向量 / Milvus 可选） | 缺 Milvus 时降级仍可用 | 仅 Milvus（单机演示起不来） |
| 对象存储 | MinIO（S3 兼容），本地可 `test_stub` | 证据件（检索截图/报价单）可回验哈希 | 直接落数据库（备份与迁移代价高） |
| 前端 | Vue3 + Vite + Element Plus | 表格密集型企业应用，团队熟悉 | React（生态差异，不构成决策理由） |
| 异步 | 任务中心线程池 + 任务表 | 预测/批量测算耗时，需可查询进度 | Celery（当前规模无需引入 broker 运维） |
| 测试 | pytest + 自研探针脚本 | 探针按业务域分文件，失败定位快 | 仅单测（跨库路由必须跑真库验证） |

---

## 7. 数据架构概要

![图 4 数据架构](attachments/选品Agent-图4-数据架构.png)

### 7.1 选品域 14 张表（全部在 MySQL 业务主库）

| 分组 | 表 | 说明 | 关键约束 |
| --- | --- | --- | --- |
| 流水线 | `selection_runs` | 扫描任务、漏斗、门槛 | 按组织隔离 |
| 流水线 | `selection_items` | 商品库、三区、stage、上次决策 | `(org_id, platform_item_id)` 幂等 |
| 流水线 | `selection_snapshots` | 每日采集快照 | 商品+日期唯一（去重） |
| 流水线 | `selection_decisions` | 决策留痕（只追加） | 不更新、不删除 |
| 测算与证据 | `selection_offers` | 多货源核价 | 单商品仅一条 `is_selected` |
| 测算与证据 | `selection_cost_models` | 成本版本（含汇率/规则/缺项） | 只追加 |
| 测算与证据 | `selection_risk_checks` | 商标/专利/合规 + 证据 | 结论枚举 |
| 测算与证据 | `selection_questions` | 12 类缺项问答 | `OPEN → ANSWERED/WAIVED` |
| 归档与评分 | `product_research_profiles` | 研究档案 | — |
| 归档与评分 | `product_research_sources` | 数据来源与可信度 | — |
| 归档与评分 | `product_weekly_facts` | 周事实（销量/价格/评分） | 档案+周唯一 |
| 归档与评分 | `product_selection_results` | 打分结果 + 缺维度披露 | 档案唯一 |
| 归档与评分 | `product_reviews` / `product_test_decisions` | 评审与测款决策 | 审批人 ≠ 提交人 |

### 7.2 依赖域（只读引用，不建跨库外键）

| 依赖 | 库 | 用途 | 时效说明 |
| --- | --- | --- | --- |
| `product_skus` / `suppliers` / `replenishment_cost_cards` | MySQL | 已有 SKU 的成本卡与货源 | 强一致（同库） |
| `orders` / `order_items` | MySQL | 真实动销（同款历史） | 强一致 |
| `sku_daily_sales` | PG | 销量趋势（打分输入） | 同步延迟（分钟级），接口回传数据时间 |
| `forecast_results` | PG | 未来需求（补货联动） | 同上 |

### 7.3 版本化与留痕设计

| 需要回答的问题 | 落在哪 |
| --- | --- |
| 当时用的汇率是多少、什么时候取的？ | `selection_cost_models.fx_rate / fx_source / fx_at` |
| 当时用的平台费率/物流规则版本？ | `selection_cost_models.rules`（JSON） |
| 缺了哪些输入？ | `selection_cost_models.missing_inputs` |
| 谁在什么时候基于哪条成本模型做的决定？ | `selection_decisions.context.cost_model_id / margin / open_questions` |
| 这个商品在窗口期内价格怎么变的？ | `selection_snapshots`（按日）+ `GET /env-analysis/items/{id}/profit-history` |

### 7.4 跨库一致性

- **写**：选品域全部写 MySQL，单事务（成本模型 + 状态 + 提问/决策一次提交）。
- **读**：分析数据从 PG 读，读到的是"上次同步后的快照"，接口返回里带数据时间。
- **同步**：业务库产生 `order.*` 等事件 → Outbox → Worker/脚本消费 → 写 PG 宽表 → 每日对账。
- **对账**：`sync_analytics.py --reconcile` 按 `(org_id, stat_date)` 比对件数与金额；当前基线 30 天窗口 **14,527 件 / 933,121.49 元，差异 0**。
- **禁止**：跨库 JOIN、跨库事务、双写。

---

## 8. 接口概要

### 8.1 端点分组（选品 26 个）

| 分组 | 端点 | 权限 | 说明 |
| --- | --- | --- | --- |
| 任务 | `GET/POST /product-selection/runs`、`GET /runs/{id}`、`GET /workspace/overview` | `product:view` / `selection:manage` | 列表、创建、详情、工作台概览 |
| 商品库 | `GET/POST /items`、`GET /items/{id}`、`GET /items/{id}/snapshots` | 同上 | 三区筛选、详情、快照 |
| 货源核价 | `POST /items/{id}/offers`、`POST /items/{id}/offers/{offer_id}/select` | `selection:manage` | 多货源比价与选定 |
| 测算 | `POST /items/{id}/profit`、`POST /profit-calc` | `selection:manage` | 单商品测算 / 免建单快速测算 |
| 风险 | `POST /items/{id}/risks` | `selection:manage` | 商标/专利/合规记录 + 证据 |
| 决策 | `POST /items/{id}/decision`、`POST /items/{id}/recheck` | `selection:review` / `selection:manage` | 决策与复查 |
| 待确认 | `GET /questions`、`POST /questions/{qid}/resolve` | `product:view` / `selection:manage` | 12 类提问闭环 |
| 旧版档案 | `GET/POST /profiles`、`/profiles/{id}`、`/sources`、`/facts`、`/analyze`、`/review`、`/decision`、`GET /results` | 同上 | 研究档案 + 加权打分（M3） |

### 8.2 统一响应与错误码

- 响应信封：`{code, message, data, request_id, timestamp}`；分页多带 `total/page/page_size/pages`。
- 业务拒绝一律 **4xx + 明确 message**，不用 500 兜底：

| 场景 | 状态码 | message 示例 |
| --- | --- | --- |
| 未登录 | 401 | `Not authenticated` |
| 无权限 | 403 | `缺少权限：selection:review` |
| 缺少必填 | 422 | 字段级明细 |
| 对象不存在（含跨组织） | 404 | `商品不存在` |
| 业务规则拒绝 | 400 / 409 | `仍有 2 个待确认问题未处理，不能标记为尝试`、`利润测算未达标或缺失，不能标记为尝试`、`决定尝试或放弃必须填写理由` |
| 依赖缺失 | 503 | `DEPENDENCY_MISSING: prophet 未安装`（不静默换算法） |

### 8.3 幂等与并发

| 操作 | 幂等手段 | 说明 |
| --- | --- | --- |
| 建商品 | `(org_id, platform_item_id)` 唯一 | 重复提交返回既有记录 |
| 采集快照 | `(item_id, snapshot_date)` 唯一 | 同日重复采集不放大样本 |
| 测算 | 每次新增一行（版本化） | 重复测算不覆盖，便于对比 |
| 决策 | 允许重复提交但留痕多条 | 以最后一条为准，历史保留 |
| 跨库事件 | `order-synced:<id>` 等幂等键 | 重复投递不重复消费 |

---

## 9. 部署架构概要

![图 5 部署架构](attachments/选品Agent-图5-部署架构.png)

| 组件 | 形态 | 说明 |
| --- | --- | --- |
| Nginx | 容器 | 静态资源 + `/api` 反代 |
| frontend | Vue3 构建产物 | 三个页面：`/product-selection`、`/product-selection/workbench`、`/product-selection/env` |
| backend API | uvicorn，2 workers | `:8000`（单库）/ `:8002`（双库实测端口）；无状态可扩 |
| worker | 独立进程 | `alembic upgrade head && run_worker`，消费 Outbox |
| MySQL 8 | 容器/托管 | 业务主库 107 表（选品 14 张）；`docker-entrypoint-initdb.d` 自动建表 |
| PostgreSQL 17 | 容器/托管 | 分析库 19 对象；只读聚合 |
| Redis | 容器 | 缓存/限流；不可用降级内存 |
| MinIO | 容器 | 证据件与导出；本地可 `test_stub` |
| Milvus（可选） | `profile=milvus` | 默认不启动；缺失时向量检索降级并标注 |

**部署形态三选一**：单库（全 PG，最快跑起来）/ 双库（MySQL + PG，验收基线）/ Docker 全栈（含可选 Milvus）。
命令与自检清单见《部署文档》，本节不重复。

**资源基线**：2C4G 起步；若同机再跑 Milvus 另加 1–2 GB。实测 2 GB 单机上"API + MySQL + PG + 全量 pytest"会因内存不足把数值拟合拖慢到分钟级，
因此验收顺序固定为：探针/冒烟 → 停 API → pytest → 重启 API。

---

## 10. 非功能设计

### 10.1 性能

| 场景 | 目标 | 实测（本地 2C2G） | 手段 |
| --- | --- | --- | --- |
| 单商品测算 | < 300 ms | 十毫秒级 | 纯函数计算，无外部调用 |
| 商品库列表（分页 20） | < 500 ms | 百毫秒级 | 索引 `(org_id, bucket, id)`；不做 N+1 |
| 工作台概览 | < 800 ms | 百毫秒级 | 聚合查询 + 一次分组统计 |
| 批量测算（100 商品） | 异步任务不阻塞请求 | 任务中心排队 | 任务表 + 线程池 |
| 分析类聚合（跨库参照） | 见下 | 全组织 84 店 × 740 SKU **13.5 s / 53,490 行** | 只枚举真实 (店,SKU) 组合 + 批量预载 + 批量 flush |

### 10.2 可用性

- API 无状态，水平扩展；任务重试有上限与退避，失败进死信可查询（`/outbox/events` 返回 `dead_letter_total`）。
- 单库不可用 → 启动即 fail-fast（不带着坏配置起服务）；分析库不可用 → 选品主流程仍可走（打分用已有档案，趋势标注不可用）。
- 关键依赖的降级都**显式可见**（§11）。

### 10.3 安全

| 面向 | 措施 |
| --- | --- |
| 认证 | JWT access + refresh；密码 bcrypt |
| 授权 | 36 个权限码；`product:view` / `selection:manage` / `selection:review` 三档 |
| 多租户 | 所有读写强制 `org_id`；跨组织访问返回 404（不泄露存在性） |
| 审计 | 写操作落 `audit_logs`；决策落 `selection_decisions`；登录落 `login_logs` |
| 输入 | Pydantic 校验 + 金额/汇率范围约束；禁止前端传 `org_id` |
| 只读 SQL | BI 侧只读守卫（拦 DML、未知表、危险函数、自动注入 org 与 limit） |
| 证据件 | 对象存储下载需鉴权，`/storage/objects/{id}/verify` 可回验哈希 |

### 10.4 可维护性与可观测

- 每个结论都能追到输入（§7.3）；每次拒绝都有业务码与 message。
- 探针脚本按业务域拆分：`verify_selection.py`（32 项）、`verify_env_dynamics.py`（32 项）、`verify_split_b*`（116 项）、`smoke_test.py`（174 项）。
- 日志：请求级 `request_id` + 访问日志耗时；任务级 `task_logs`。

### 10.5 国际化与可访问性（现状）

- 界面中文为主；商品标题/买家消息支持多语言字段（`language`）。
- 表格类页面支持键盘操作与分页；移动端仅保证可读（不做专用适配，见 §12.1 R-6）。

---

## 11. 异常与容错设计

![图 6 异常与容错](attachments/选品Agent-图6-异常与容错.png)

### 11.1 异常分类与处理策略

| 类别 | 例子 | 处理 | 呈现 |
| --- | --- | --- | --- |
| **输入缺失** | 拿货价/汇率/发货模式缺失 | 不计算，生成待确认提问 | 商品进 PENDING，`uncertainty_reason` 写明缺项 |
| **输入非法** | 发货模式非 FBM/FBA、售价 ≤ 0 | `ValueError` → 400 | 明确字段级提示 |
| **业务规则拒绝** | 有未决问题却提交 `TRY` | 400 + 原因 | 前端提示"先处理 N 个待确认" |
| **数据不足** | 周事实样本太少无法打分 | 不给分，附 `warnings` | 页面显示"数据不足，未评分" |
| **依赖未安装** | 预测依赖缺包 | `DEPENDENCY_MISSING` | 明确报错，不静默换算法 |
| **外部服务不可用** | LLM/MinIO/Milvus/Redis | 降级 + 标注 | `is_mock` / `production_ready` / `redis_backend` / `degraded` |
| **并发/重复** | 重复提交同一商品 | 幂等键/唯一约束 | 返回既有记录，不产生重复行 |
| **跨库不一致** | 对账差异 ≠ 0 | 对账报警（返回码 2） | 报告落 `sync_reconcile_report` |

### 11.2 三条硬规则（写进代码，不靠自觉）

1. **缺项不猜**：`compute_cost` 只要 `missing` 非空，`total_cost/margin/passes_threshold` 全为 `null`；`_refresh_state` 因此只能判 PENDING。
2. **不许假成功**：`is_mock`、`production_ready`、`degraded`、`delivery_attempted=false`（客服未投递）这类字段必须如实。
3. **不静默切换**：算法不可用报 `MODEL_UNAVAILABLE`；数据源切换要留痕（`fx_source`、`rules` 版本）。

### 11.3 失败后的可观测性

| 问题 | 看哪里 |
| --- | --- |
| 这个商品为什么在待确认？ | `selection_items.uncertainty_reason` + `selection_questions` |
| 这个排除是谁定的？ | `selection_items.exclude_code/reason`（`LOW_MARGIN`=系统算的，`MANUAL`=人定的） |
| 当时成本怎么来的？ | `selection_cost_models`（含 `missing_inputs`） |
| 同步是否落后？ | `sync_source_offset` / `sync_reconcile_report` |
| 谁动过这个商品？ | `audit_logs` + `selection_decisions` |

### 11.4 重试与补偿

- 任务中心：失败重试 `max_retries=3`，带退避；耗尽进死信。
- Outbox：失败保留 PENDING，位点只推进成功游标；死信可查询、可重放。
- 选品写操作：单库事务，失败整体回滚，用户可安全重试（幂等约束兜底）。

---

## 12. 风险与演进

### 12.1 风险登记

| 编号 | 风险 | 影响 | 当前缓解 | 后续 |
| --- | --- | --- | --- | --- |
| R-1 | 采集数据来源合规与稳定性 | 数据断流会影响打分与决策 | 以"用户提供 + 可核实链接"为主，来源记 `product_research_sources` | 接入合规数据服务商；建立来源 SLA |
| R-2 | 汇率/费率变化导致结论过期 | 旧结论看起来仍"达标" | `fx_at`、`rules` 版本、`recheck` 复查 | 参数变更自动触发受影响商品重算（已有 `recalc_tasks`，可扩为定时） |
| R-3 | AI 抽取误差（类目、规格、政策幅度） | 错误进入测算 | 抽取结果落库可人工改；不确定即提问 | 引入抽取置信度阈值 + 抽样复核报表 |
| R-4 | 三区规则过于刚性 | 极端场景需要人工覆盖 | 提供 `HOLD` 与 `RESTORE` 留痕路径 | 增加"规则覆盖申请 + 审批"通道 |
| R-5 | 双库同步延迟 | 趋势数据落后 | 接口回传数据时间 | 关键指标改近实时（CDC） |
| R-6 | 移动端体验 | 外出时看板不便 | 保证可读 | 选品工作台做响应式 |
| R-7 | 单机 2 GB 内存下的验收顺序 | 误判"卡死" | 文档固定验收顺序 | CI 机器规格提升到 4 GB+ |
| R-8 | 成本卡覆盖不全 | 补货/选品联动断点 | 已有 740 SKU 对齐 | 新 SKU 建档即要求成本卡 |

### 12.2 演进路线

| 阶段 | 主题 | 关键动作 |
| --- | --- | --- |
| 近期（1 个月） | 数据可信度 | 抽取置信度 + 来源 SLA 看板；`recheck` 定时化 |
| 中期（1 季度） | 决策智能化 | 基于历史 `selection_decisions` 做"决策一致性分析"（同样证据是否被同样处理），仍不自动决策 |
| 中期（1 季度） | 生态联动 | 选品结论 → 自动生成补货试单草案（人工确认后下单） |
| 远期 | 闭环校准 | 用测款实际结果反哺打分权重（可配置、可回滚） |

### 12.3 演进时必须保持不变的三件事

1. **三区与留痕语义**：任何新策略都只能作为"新一次判断"，不得改写历史。
2. **缺项不猜**：新增维度若不完整，只能进 PENDING。
3. **显式降级**：新增能力若未配置，必须能在接口里看出来。

---

## 13. 验收对照（本篇设计对应的实测证据）

| 设计点 | 验收方式 | 当前结果 |
| --- | --- | --- |
| 三区状态机、缺项提问、决策守卫 | `python3 scripts/verify_selection.py` | **32/32** |
| 测算纯函数（FBM/FBA、缺项不给结论） | `pytest tests/test_selection_pricing.py -q` | **11 passed** |
| 环境与政策（六维可信度、适用性） | `python3 scripts/verify_env_dynamics.py` | **32/32** |
| 端到端（含选品链路） | `python3 scripts/smoke_test.py` | **174/174** |
| 全量单测与流程 | `pytest -q` | **372 passed** |
| 双库归属与同步 | `verify_split_routing/mode/b2…b6` | **116/116** |
| 部署静态校验 | `python3 scripts/validate_deploy.py` | **43 PASS / 2 WARN / 0 FAIL** |
| 界面实拍 | `node scripts/probe-workbench.mjs` | 三区入口/卡片数/缩略图数断言通过 |

---

## 附录 A　图示清单与重生成方式

| 图 | 文件 | 内容 |
| --- | --- | --- |
| 图 1 | `attachments/选品Agent-图1-总体架构.png` | 六层架构与跨层约束 |
| 图 2 | `attachments/选品Agent-图2-模块划分.png` | 8 个模块 + 职责边界 + 测试载体 |
| 图 3 | `attachments/选品Agent-图3-主流程.png` | 八阶段流水线 + 三区状态机 + 验收口径 |
| 图 4 | `attachments/选品Agent-图4-数据架构.png` | 14 张选品表 + 依赖域 + 读写边界 |
| 图 5 | `attachments/选品Agent-图5-部署架构.png` | 部署拓扑 + 可选组件 + 部署即验收 |
| 图 6 | `attachments/选品Agent-图6-异常与容错.png` | 六类异常路径 + 可观测性 + 红线 |

```bash
cd backend && python3 scripts/gen_selection_design_figs.py
# 输出：docs/attachments/选品Agent-图{1..6}-*.png（纯 matplotlib 绘制，无需外部服务）
```

## 附录 B　关键代码索引

| 关注点 | 文件:符号 |
| --- | --- |
| 成本分项与缺项判定 | `app/agents/product_selection/pricing.py:compute_cost / _missing` |
| 利润与打分 | `app/agents/product_selection/calculators.py:calculate_profit / score_item` |
| 情景与蒙特卡洛 | `app/agents/product_selection/strategy.py:simulate / monte_carlo / _breakeven_price` |
| 三区状态机 | `app/services/selection_service.py:_refresh_state` |
| 决策守卫与复查 | `app/services/selection_service.py:decide / recheck` |
| 提问码字典 | `app/services/selection_service.py:QUESTION_CODES` |
| 建档与打分服务 | `app/agents/product_selection/service.py:ProductSelectionService` |
| 环境事件提取 | `app/agents/product_selection/env_agent.py:extract_events` |
| 六维可信度 | `app/agents/product_selection/policy_agent.py:credibility_6d` |
| API 契约 | `app/api/v1/product_selection.py`、`app/api/v1/env_dynamics.py` |
| 前端三页 | `frontend/src/views/product-selection/{Index,Workbench,EnvCenter}.vue` |
