# 商品选品 Agent 详细设计文档

## 1. 文档信息

| 项目 | 内容 |
|---|---|
| 版本 | 0.2，设计评审草案；未冻结 |
| 目的 | 指导选品研究评分路径的开发、联调与测试，并暴露现状与目标差异 |
| 范围 | 研究档案、来源、周度事实、评分、评审，以及相关 Agent 运行记录；不覆盖选品工作台 v2 所有接口 |
| 读者 | 选品、前后端、测试、数据、运维及安全人员 |
| 基线 | `selection-overview-design.md`，`需求实现-选品阶段.md`，当前 `app/api/v1/product_selection.py`、`app/agents/product_selection/`、`app/agents/graph/`、`app/models/selection.py`、`frontend/src/views/product-selection/Index.vue` |
| 修订 | 0.2：重新核查源码，加入接口、实体、异常、事务与追溯；未经设计门禁审批 |

术语：研究档案是一次待研究商品的业务记录；周事实是该档案的周期销量/收入等事实；Skill 是 Agent 可调用的技能；Agent run 是图运行记录；工作台 v2 是相邻的商品候选和报价等链路；`has_data=false` 是业务缺数结果，不代表图失败。

## 2. 设计范围与需求追溯

以下需求编号为本文追溯标识，不冒充已冻结的外部需求编号。原始需求与业务确认尚待补充。

| 编号 | 需求 | 设计与接口 | 表 | 测试要点 |
|---|---|---|---|---|
| SEL-D01 | 维护档案及来源 | 5.1；POST profiles、sources | profiles、sources | 组织隔离、必填名称 |
| SEL-D02 | 录入周度事实 | 5.1；POST facts | weekly_facts | 日期、币种、数值校验 |
| SEL-D03 | 运行评分、缺数可解释 | 5.2、7.4、8；Agent runs、analyze | profiles、facts、sources、results | 缺事实、混币、未知成本、权重 |
| SEL-D04 | 查看和提交评审 | 5.3、7.6；POST review | reviews、profiles | 权限、决策枚举、状态 |
| SEL-D05 | 查看运行轨迹 | 5.4、7.7；GET agent run | agent_runs、agent_messages、skill_executions | 组织隔离、失败记录 |
| SEL-D06 | 未知成本不能伪造利润 | 8；POST profit-calc | 来源及结果 | null、零收入与混币 |

假设与约束：此轮以研究评分为一个可交付边界；按当前源码记录接口，未知项标为待确认；单库和双库并存，部署决策未冻结。权重有效范围、性能 SLA、评审独立性、事件/幂等协议、全业务异常规范均待确认。

## 3. 总体设计概述

浏览器 Vue 选品分析页通过 Axios API 层访问 FastAPI。`POST /agents/product_selection/runs` 经过认证、LangGraph 的 guard/plan/route、`selection.analyze` Skill、业务 Service，再操作数据库。`POST /product-selection/profiles/{pid}/analyze` 是现有业务直连评分，绕过 LangGraph 运行记录；两者都不是多专家协作。工作台 v2 通过 SelectionService 形成另一路业务边界。

本模块评分为同步请求。Agent 内部 `RunRecorder` 和评分服务各自提交；不能保证整条链一次原子提交。模型、Prompt 与向量检索不在当前评分执行图中。技术选型详见 `selection-overview-design.md` 6；生产数据库拓扑及 CI/CD 待确认。

## 4. 用例图

![选品研究评分用例图](./attachments/selection-uml/01-usecase.svg)

图源 `docs/attachments/selection-uml/01-usecase.puml`，图像 `docs/attachments/selection-uml/01-usecase.svg`。操作员维护事实并运行评分，评分包含组织/权限、事实/币种核验；缺数和未知成本属于可发生的扩展情形；评审是独立受控操作。注意用户图形中的角色关系表示业务关联，不代替服务端权限。

## 5. 模块详细设计

### 5.1 档案、来源及周事实

职责：以当前用户组织创建、查询研究档案，添加来源和周事实。API：profiles、sources、facts，持久化对应三张研究表。`ProfileIn.name`、`SourceIn.source_name`、`FactIn.week_start` 为模式必填；日期字符串由服务解析。事实默认销量/收入 0、币种 CNY、数据来源 MOCK；这些默认值不等于已验证的真实业务事实。`add_source` 与 `add_weekly_fact` 先按组织查档案，随后提交。成本从该档案来源 payload 的首个 `unit_cost` 非空值取得，未定义排序、有效期或币种换算；这会导致成本来源优先级不稳定，列入评审风险。

### 5.2 LangGraph 评分

![选品评分类图](./attachments/selection-uml/02-class.svg)

图源 `docs/attachments/selection-uml/02-class.puml`，图像 `docs/attachments/selection-uml/02-class.svg`。类图显示 Agent、Graph、Skill、Service 和实体之间的实际职责，持久实体的多重性是基于外键的概念关系，ORM 未必声明 relationship。

![评分请求与异常时序](./attachments/selection-uml/03-sequence-score.svg)

图源 `docs/attachments/selection-uml/03-sequence-score.puml`；图像 `docs/attachments/selection-uml/03-sequence-score.svg`。图中跨层依次为接入、网关、工作流、选品执行和持久化；包含成功、无事实/混币及异常路径。SVG 和 PNG 均由同名 PlantUML 源渲染。

请求 `action=analyze`；参数由 plan `_payload` 提取 `profile_id`、`weights`，Skill 执行权限校验并委派 `ProductSelectionService.analyze`。业务失败与图失败应区分：不存在档案抛 ValueError；无事实或混币返回 `has_data=false`；真实异常进入图失败。`requires_human_confirm` 仅为标志，不实现可恢复的中断审批；选品 analyze 不在当前审批动作清单。

### 5.3 评审与决策

评审 `APPROVE|REJECT|REVISE`，`review` 先验证决策与组织内档案，再新增 ProductReview；非 REJECT 时 profile 变 REVIEWED，REJECT 时 RESEARCH。评审不能理解为自动采购。测款决策为相邻业务接口，本文不假定可以通过 Agent 自动审批。

![人工评审时序图](./attachments/selection-uml/04-sequence-review.svg)

图源 `docs/attachments/selection-uml/04-sequence-review.puml`：评审经过独立业务 API，而不是 LangGraph 图。

![评分活动图](./attachments/selection-uml/05-activity.svg)

图源 `docs/attachments/selection-uml/05-activity.puml`：业务缺数不写评分；异常进入失败分支。

![研究档案状态图](./attachments/selection-uml/06-state.svg)

图源 `docs/attachments/selection-uml/06-state.puml`：状态图描述当前服务实际赋值，并非严格状态机；PRODUCE 仅要求存在评审记录，不等于评审已通过。

### 5.4 运行记录及事务

运行记录以 `agent_runs.id` 关联消息和技能执行；查询 API 使用当前组织过滤。RunRecorder.start、message、skill 及 service.analyze 内部均可提交；图失败后可能已有业务结果或部分运行记录。请求失败时不能承诺整次操作均回滚。无现成幂等键和并发去重保证；重复评分可新增多个结果。记录器按组织记录数生成运行号的并发安全与唯一性需单独核查。

## 6. 数据库表设计

下表基于 SQLAlchemy 当前 ORM 元数据，不等同于实际数据库已迁移状态。类型以 ORM 声明展示；默认值区分 Python 客户端默认和数据库默认；无明确默认显示“无”。主键、外键与索引列出模型声明；业务含义从名称及源码归纳，未列举的业务枚举需核对。组织审计通用字段包括 `org_id`、`created_at`、`updated_at`、`created_by`、`updated_by`；当前这些表未普遍声明软删除字段，生命周期/清理策略待确认。

### 6.1 `product_research_profiles`

| 字段 | 类型/长度 | 可空 | Python 默认 / 数据库默认 | 主键/外键/唯一 | 用途 |
|---|---|---|---|---|---|
| name | VARCHAR(500) | 否 | 无 / 无 | — | 见字段名及业务上下文 |
| category | VARCHAR(200) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| target_platform | VARCHAR(100) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| target_market | VARCHAR(100) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| status | VARCHAR(50) | 否 | RESEARCH / 无 | — | 状态，取值见业务说明 |
| notes | TEXT | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| data_source | VARCHAR(50) | 否 | MOCK / 无 | — | 见字段名及业务上下文 |
| id | INTEGER | 否 | 无 / 无 | 主键  | 标识 |
| org_id | INTEGER | 否 | 无 / 无 | 外键→organizations.id | 组织 |
| created_at | DATETIME | 否 | Python callable / 无 | — | 创建时间 |
| updated_at | DATETIME | 否 | Python callable / 无 | — | 更新时间 |
| created_by | INTEGER | 是 | 无 / 无 | — | 创建人 |
| updated_by | INTEGER | 是 | 无 / 无 | — | 更新人 |

索引：`ix_product_research_profiles_id`（id）；`ix_product_research_profiles_org_id`（org_id）。查询场景：按组织、关联标识和状态查找；实际执行计划待验证。

### 6.2 `product_research_sources`

| 字段 | 类型/长度 | 可空 | Python 默认 / 数据库默认 | 主键/外键/唯一 | 用途 |
|---|---|---|---|---|---|
| profile_id | INTEGER | 否 | 无 / 无 | 外键→product_research_profiles.id | 档案关联 |
| source_type | VARCHAR(50) | 否 | 无 / 无 | — | 见字段名及业务上下文 |
| source_name | VARCHAR(300) | 否 | 无 / 无 | — | 见字段名及业务上下文 |
| reference | VARCHAR(500) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| fetched_at | DATETIME | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| confidence | FLOAT | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| payload | JSON | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| id | INTEGER | 否 | 无 / 无 | 主键  | 标识 |
| org_id | INTEGER | 否 | 无 / 无 | 外键→organizations.id | 组织 |
| created_at | DATETIME | 否 | Python callable / 无 | — | 创建时间 |
| updated_at | DATETIME | 否 | Python callable / 无 | — | 更新时间 |
| created_by | INTEGER | 是 | 无 / 无 | — | 创建人 |
| updated_by | INTEGER | 是 | 无 / 无 | — | 更新人 |

索引：`ix_product_research_sources_org_id`（org_id）；`ix_product_research_sources_profile_id`（profile_id）；`ix_product_research_sources_id`（id）。查询场景：按组织、关联标识和状态查找；实际执行计划待验证。

### 6.3 `product_weekly_facts`

| 字段 | 类型/长度 | 可空 | Python 默认 / 数据库默认 | 主键/外键/唯一 | 用途 |
|---|---|---|---|---|---|
| profile_id | INTEGER | 否 | 无 / 无 | 外键→product_research_profiles.id | 档案关联 |
| week_start | DATETIME | 否 | 无 / 无 | — | 见字段名及业务上下文 |
| net_sales_qty | INTEGER | 否 | 0 / 无 | — | 见字段名及业务上下文 |
| net_revenue | NUMERIC(18, 2) | 否 | 0.0 / 无 | — | 见字段名及业务上下文 |
| gross_profit | NUMERIC(18, 2) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| competition_index | FLOAT | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| trend_score | FLOAT | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| currency | VARCHAR(10) | 否 | USD / 无 | — | 见字段名及业务上下文 |
| data_source | VARCHAR(50) | 否 | MOCK / 无 | — | 见字段名及业务上下文 |
| id | INTEGER | 否 | 无 / 无 | 主键  | 标识 |
| org_id | INTEGER | 否 | 无 / 无 | 外键→organizations.id | 组织 |
| created_at | DATETIME | 否 | Python callable / 无 | — | 创建时间 |
| updated_at | DATETIME | 否 | Python callable / 无 | — | 更新时间 |
| created_by | INTEGER | 是 | 无 / 无 | — | 创建人 |
| updated_by | INTEGER | 是 | 无 / 无 | — | 更新人 |

索引：`ix_product_weekly_facts_profile_id`（profile_id）；`ix_product_weekly_facts_id`（id）；`ix_product_weekly_facts_org_id`（org_id）。查询场景：按组织、关联标识和状态查找；实际执行计划待验证。

### 6.4 `product_selection_results`

| 字段 | 类型/长度 | 可空 | Python 默认 / 数据库默认 | 主键/外键/唯一 | 用途 |
|---|---|---|---|---|---|
| profile_id | INTEGER | 否 | 无 / 无 | 外键→product_research_profiles.id | 档案关联 |
| total_score | FLOAT | 否 | 无 / 无 | — | 见字段名及业务上下文 |
| score_breakdown | JSON | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| competition_score | FLOAT | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| profit_score | FLOAT | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| trend_score | FLOAT | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| estimated_cost | NUMERIC(18, 4) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| estimated_profit | NUMERIC(18, 2) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| currency | VARCHAR(10) | 否 | USD / 无 | — | 见字段名及业务上下文 |
| recommendation | VARCHAR(50) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| has_unknown_cost | BOOLEAN | 否 | False / 无 | — | 见字段名及业务上下文 |
| id | INTEGER | 否 | 无 / 无 | 主键  | 标识 |
| org_id | INTEGER | 否 | 无 / 无 | 外键→organizations.id | 组织 |
| created_at | DATETIME | 否 | Python callable / 无 | — | 创建时间 |
| updated_at | DATETIME | 否 | Python callable / 无 | — | 更新时间 |
| created_by | INTEGER | 是 | 无 / 无 | — | 创建人 |
| updated_by | INTEGER | 是 | 无 / 无 | — | 更新人 |

索引：`ix_product_selection_results_org_id`（org_id）；`ix_product_selection_results_id`（id）；`ix_product_selection_results_profile_id`（profile_id）。查询场景：按组织、关联标识和状态查找；实际执行计划待验证。

### 6.5 `product_reviews`

| 字段 | 类型/长度 | 可空 | Python 默认 / 数据库默认 | 主键/外键/唯一 | 用途 |
|---|---|---|---|---|---|
| profile_id | INTEGER | 否 | 无 / 无 | 外键→product_research_profiles.id | 档案关联 |
| reviewer_id | INTEGER | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| decision | VARCHAR(50) | 否 | 无 / 无 | — | 见字段名及业务上下文 |
| comment | TEXT | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| created_at | DATETIME | 否 | Python callable / 无 | — | 创建时间 |
| id | INTEGER | 否 | 无 / 无 | 主键  | 标识 |
| org_id | INTEGER | 否 | 无 / 无 | 外键→organizations.id | 组织 |
| updated_at | DATETIME | 否 | Python callable / 无 | — | 更新时间 |
| created_by | INTEGER | 是 | 无 / 无 | — | 创建人 |
| updated_by | INTEGER | 是 | 无 / 无 | — | 更新人 |

索引：`ix_product_reviews_profile_id`（profile_id）；`ix_product_reviews_id`（id）；`ix_product_reviews_org_id`（org_id）。查询场景：按组织、关联标识和状态查找；实际执行计划待验证。

### 6.6 `product_test_decisions`

| 字段 | 类型/长度 | 可空 | Python 默认 / 数据库默认 | 主键/外键/唯一 | 用途 |
|---|---|---|---|---|---|
| profile_id | INTEGER | 否 | 无 / 无 | 外键→product_research_profiles.id | 档案关联 |
| decision | VARCHAR(50) | 否 | 无 / 无 | — | 见字段名及业务上下文 |
| reason | TEXT | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| decided_by | INTEGER | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| decided_at | DATETIME | 否 | Python callable / 无 | — | 见字段名及业务上下文 |
| id | INTEGER | 否 | 无 / 无 | 主键  | 标识 |
| org_id | INTEGER | 否 | 无 / 无 | 外键→organizations.id | 组织 |
| created_at | DATETIME | 否 | Python callable / 无 | — | 创建时间 |
| updated_at | DATETIME | 否 | Python callable / 无 | — | 更新时间 |
| created_by | INTEGER | 是 | 无 / 无 | — | 创建人 |
| updated_by | INTEGER | 是 | 无 / 无 | — | 更新人 |

索引：`ix_product_test_decisions_org_id`（org_id）；`ix_product_test_decisions_profile_id`（profile_id）；`ix_product_test_decisions_id`（id）。查询场景：按组织、关联标识和状态查找；实际执行计划待验证。

### 6.7 `agent_runs`

| 字段 | 类型/长度 | 可空 | Python 默认 / 数据库默认 | 主键/外键/唯一 | 用途 |
|---|---|---|---|---|---|
| run_no | VARCHAR(64) | 否 | 无 / 无 | — | 见字段名及业务上下文 |
| agent_id | VARCHAR(60) | 否 | 无 / 无 | — | 见字段名及业务上下文 |
| agent_name | VARCHAR(200) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| action | VARCHAR(60) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| status | VARCHAR(30) | 否 | RUNNING / 无 | — | 状态，取值见业务说明 |
| graph_version | VARCHAR(32) | 否 | lg1 / 无 | — | 见字段名及业务上下文 |
| thread_id | VARCHAR(64) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| user_id | INTEGER | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| input_payload | JSON | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| output | JSON | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| error_code | VARCHAR(60) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| error_message | TEXT | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| nodes_executed | JSON | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| path_taken | JSON | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| requires_approval | INTEGER | 否 | 0 / 无 | — | 见字段名及业务上下文 |
| approval_ref | VARCHAR(120) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| duration_ms | INTEGER | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| started_at | DATETIME | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| finished_at | DATETIME | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| id | INTEGER | 否 | 无 / 无 | 主键  | 标识 |
| org_id | INTEGER | 否 | 无 / 无 | 外键→organizations.id | 组织 |
| created_at | DATETIME | 否 | Python callable / 无 | — | 创建时间 |
| updated_at | DATETIME | 否 | Python callable / 无 | — | 更新时间 |
| created_by | INTEGER | 是 | 无 / 无 | — | 创建人 |
| updated_by | INTEGER | 是 | 无 / 无 | — | 更新人 |

索引：`ix_agent_runs_org_id`（org_id）；`ix_agent_runs_id`（id）；`ix_agent_runs_org_agent_status`（org_id,agent_id,status）；`ix_agent_runs_thread_id`（thread_id）；`ix_agent_runs_agent_id`（agent_id）；`ix_agent_runs_status`（status）；`ix_agent_runs_run_no`（run_no）。查询场景：按组织、关联标识和状态查找；实际执行计划待验证。

### 6.8 `agent_messages`

| 字段 | 类型/长度 | 可空 | Python 默认 / 数据库默认 | 主键/外键/唯一 | 用途 |
|---|---|---|---|---|---|
| run_id | INTEGER | 否 | 无 / 无 | 外键→agent_runs.id | 运行关联 |
| role | VARCHAR(20) | 否 | 无 / 无 | — | 见字段名及业务上下文 |
| content | TEXT | 否 | 无 / 无 | — | 见字段名及业务上下文 |
| node | VARCHAR(120) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| step | INTEGER | 否 | 0 / 无 | — | 见字段名及业务上下文 |
| payload | JSON | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| token_estimate | INTEGER | 否 | 0 / 无 | — | 见字段名及业务上下文 |
| id | INTEGER | 否 | 无 / 无 | 主键  | 标识 |
| org_id | INTEGER | 否 | 无 / 无 | 外键→organizations.id | 组织 |
| created_at | DATETIME | 否 | Python callable / 无 | — | 创建时间 |
| updated_at | DATETIME | 否 | Python callable / 无 | — | 更新时间 |
| created_by | INTEGER | 是 | 无 / 无 | — | 创建人 |
| updated_by | INTEGER | 是 | 无 / 无 | — | 更新人 |

索引：`ix_agent_messages_id`（id）；`ix_agent_messages_org_id`（org_id）；`ix_agent_messages_run_id`（run_id）；`ix_agent_messages_run_step`（run_id,step）。查询场景：按组织、关联标识和状态查找；实际执行计划待验证。

### 6.9 `skill_executions`

| 字段 | 类型/长度 | 可空 | Python 默认 / 数据库默认 | 主键/外键/唯一 | 用途 |
|---|---|---|---|---|---|
| run_id | INTEGER | 否 | 无 / 无 | 外键→agent_runs.id | 运行关联 |
| skill_id | VARCHAR(100) | 否 | 无 / 无 | — | 见字段名及业务上下文 |
| skill_name | VARCHAR(200) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| node_name | VARCHAR(120) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| step | INTEGER | 否 | 0 / 无 | — | 见字段名及业务上下文 |
| status | VARCHAR(30) | 否 | SUCCESS / 无 | — | 状态，取值见业务说明 |
| params | JSON | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| result | JSON | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| result_summary | VARCHAR(600) | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| error_message | TEXT | 是 | 无 / 无 | — | 见字段名及业务上下文 |
| duration_ms | FLOAT | 否 | 0.0 / 无 | — | 见字段名及业务上下文 |
| id | INTEGER | 否 | 无 / 无 | 主键  | 标识 |
| org_id | INTEGER | 否 | 无 / 无 | 外键→organizations.id | 组织 |
| created_at | DATETIME | 否 | Python callable / 无 | — | 创建时间 |
| updated_at | DATETIME | 否 | Python callable / 无 | — | 更新时间 |
| created_by | INTEGER | 是 | 无 / 无 | — | 创建人 |
| updated_by | INTEGER | 是 | 无 / 无 | — | 更新人 |

索引：`ix_skill_executions_skill_id`（skill_id）；`ix_skill_executions_run_id`（run_id）；`ix_skill_executions_org_id`（org_id）；`ix_skill_executions_org_skill`（org_id,skill_id）；`ix_skill_executions_id`（id）。查询场景：按组织、关联标识和状态查找；实际执行计划待验证。

### 6.10 表关系、索引、迁移及 DDL 示例

![实体关系图](./attachments/selection-uml/10-entity-relationship.svg)

图源 `docs/attachments/selection-uml/10-entity-relationship.puml`。

`product_research_sources.profile_id`、`product_weekly_facts.profile_id`、`product_selection_results.profile_id`、`product_reviews.profile_id`、`product_test_decisions.profile_id` 引用研究档案；`agent_messages.run_id`、`skill_executions.run_id` 引用 agent_runs。表间独立 `org_id` 过滤依赖应用层，不能把单列外键当成跨租户完整性保证。应在真实数据库核对外键、复合索引及迁移是否一致；常见读路径为 org_id+profile_id，以及 org_id+agent_id+status。数据保留、审计脱敏、备份和软删除均需业务及合规确认。

下例仅为 SQLAlchemy 根据当前 ORM 编译的 **PostgreSQL 单库参考 DDL**，不是可直接执行的生产迁移；不含所有索引，也不代表双库 MySQL 方言或真实库当前状态。部署必须以 Alembic/双库生成脚本及审核为准。

```sql
CREATE TABLE product_selection_results (
	profile_id INTEGER NOT NULL, 
	total_score FLOAT NOT NULL, 
	score_breakdown JSON, 
	competition_score FLOAT, 
	profit_score FLOAT, 
	trend_score FLOAT, 
	estimated_cost NUMERIC(18, 4), 
	estimated_profit NUMERIC(18, 2), 
	currency VARCHAR(10) NOT NULL, 
	recommendation VARCHAR(50), 
	has_unknown_cost BOOLEAN NOT NULL, 
	id SERIAL NOT NULL, 
	org_id INTEGER NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	created_by INTEGER, 
	updated_by INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(profile_id) REFERENCES product_research_profiles (id), 
	FOREIGN KEY(org_id) REFERENCES organizations (id)
)
```

## 7. 接口设计

统一前缀 `/api/v1`；受保护接口使用 `Authorization: Bearer <access_token>` 与 `Content-Type: application/json`。成功封套为 `{"code":200,"message":"...","data":...,"request_id":"..."}`；具体错误响应由 FastAPI/项目异常处理中间件决定，不能假定都具有成功封套。业务接口以下为本详细设计纳入的核心范围，其他工作台 v2 接口见源码和现有接口文档。

### 7.1 创建档案

`POST /product-selection/profiles`；权限 `selection:manage`；同步，无分页、排序、过滤；当前未声明幂等键、限流或请求级超时。

请求体：`name` string 必填；`category`、`target_platform`、`target_market`、`notes` string 或 null；`data_source` string 默认 `MOCK`。示例：`{"name":"旅行收纳袋","target_market":"US","data_source":"OPEN_PUBLIC"}`。返回 200 成功封套，data 为档案模型字段；422 Pydantic 格式错误；认证/权限失败以实际鉴权响应为准。重复提交可能创建多条。

### 7.2 查询档案

`GET /product-selection/profiles/{pid}`；`pid` 为整数路径参数，权限 `product:view`；无查询参数或请求体。200 的 data 为 `profile` 对象、`sources` 数组、`weekly_facts` 数组；跨组织或不存在返回 404 `detail`。不分页；读取无幂等副作用，超时与限流待确认。

### 7.3 添加来源与事实

`POST /product-selection/profiles/{pid}/sources`；权限 `selection:manage`。请求：`source_name` string 必填；`source_type` 默认 MOCK；`reference` string/null；`confidence` number/null；`payload` object 默认空，可包含 `unit_cost`。200 返回来源实体；档案不存在 404。无幂等保证。

`POST /product-selection/profiles/{pid}/facts`；权限 `selection:manage`。请求：`week_start` string 必填（服务按 ISO 日期解析）；`net_sales_qty` integer 默认 0；`net_revenue` number 默认 0；`gross_profit`、`competition_index`、`trend_score` number/null；`currency` 默认 CNY；`data_source` 默认 MOCK。示例：`{"week_start":"2026-11-09","net_sales_qty":10,"net_revenue":1000,"competition_index":0.2,"trend_score":80,"currency":"CNY","data_source":"INTERNAL"}`。200 返回事实实体；Pydantic 拒绝无效类型为 422，服务中 ValueError 映射为 400。无分页或幂等键；重复提交可能产生重复事实。

### 7.4 运行选品 Agent

`POST /agents/product_selection/runs`；必须认证；Agent `agent:selection` 且技能 `selection:manage`。顶层请求 `action` string/null，`params` object 默认空，`payload` object/null，`thread_id` string/null；`params` 与 `payload` 合并，后者覆盖同名字段，顶层 action 再覆盖。

请求示例：`{"action":"analyze","params":{"profile_id":7,"weights":{"market_trend":0.35,"competition":0.35,"profit":0.30}}}`。成功 data：`run_id`、`run_no`、`agent_id`、`agent_name`、`action`、`status`、`graph_version`、`nodes_executed`、`skills_used`、`steps`、`requires_human_confirm`、`duration_ms`、`data`、`error`、`success`；其中 `data.has_data` 为业务数据状态。示例：`{"code":200,"message":"Agent 运行完成（LangGraph）","data":{"run_id":1,"status":"SUCCESS","success":true,"data":{"profile_id":7,"has_data":false,"message":"暂无周度事实数据，无法生成评分。请先录入或采集合规数据。"}},"request_id":"示例"}`；省略字段只是说明用途，不是完整响应契约。

未知 agent 返回 404；图失败按错误码映射 400 或 403；实际 Skill PermissionError 的错误码映射可能不是 403，必须按真实实现测试，不能依赖统一权限语义。不存在统一请求限流、幂等与超时的已验证契约；此同步写操作不应自动重放。

### 7.5 业务直连评分

`POST /product-selection/profiles/{pid}/analyze`；`selection:manage`；请求 `{"weights":null}` 或权重对象。返回 200、data 为评分业务结果，不生成 Agent run；无档案时服务 ValueError 映射 404。该接口与 7.4 的授权和运行记录语义不同；不得视为等价替代。参数范围未充分约束；无幂等保证。

### 7.6 评审与利润计算

`POST /product-selection/profiles/{pid}/review`；`selection:review`；请求 `{"decision":"APPROVE","comment":"复核通过"}`；decision 为 APPROVE、REJECT、REVISE，由服务校验；200 返回 review_id、profile_id、decision，ValueError 映射 400。无幂等保证。

`POST /product-selection/profit-calc`；`selection:manage`；请求必填 `net_revenue` number、`units_sold` integer，可选 `unit_cost` number/null、`platform_fee_rate` 默认 0.15、`logistics_cost` 默认 0、`currency` 默认 CNY。200 返回 cost_known、net_revenue、total_cost、gross_profit、operating_profit、gross_margin、currency、warning；成本已知时还有 breakdown。无成本返回 null 利润；零收入时毛利率为 null。参数负数与合法区间是否要拒绝待业务冻结。

### 7.7 查看运行详情

`GET /agents/runs/{run_id}`；认证；路径整数；按当前 org_id 查询；不存在/跨组织 404。200 data 包含基本运行信息、input_payload、output、messages、skill_executions。无分页参数；运行可能包含输入与结果摘要，细粒度查看权限、脱敏与保留期需评审。限流与超时待确认。

### 7.8 OpenAPI、一致性与错误

FastAPI 根据 Pydantic 与路由生成 OpenAPI，具体内容以运行中的 `/openapi.json` 为准；上述以源码静态检查归纳，并非对部署环境逐项抓取验证。成功通用封套见本节；常见 400/403/404/422 由具体路径处理，未知错误为服务端错误。不存在经核验的统一业务错误码目录；错误信息不应直接包含密钥或敏感来源。

## 8. 关键业务逻辑伪代码

以下是对现状的解释性伪代码，不宣称具备尚未实现的幂等、锁或补偿：

```text
输入：认证用户、profile_id、weights；输出：业务结果或错误
前置：agent:selection 与 selection:manage；组织从认证用户获取
开始 Agent run：写运行记录（记录器内部提交）
guard 检查身份权限；plan 解析 analyze；route 调用 selection.analyze
按 org_id + profile_id 查询档案；不存在则抛错 → failed
按组织查周事实；空则返回 has_data=false（不写结果）
检查币种集合；大于 1 则返回 has_data=false（不写结果）
读取来源中的单位成本；未知则利润字段均为 null 并附警告
聚合事实，计算利润和各有效维度评分，产生建议
新增结果并将 profile.status 改为 SCREENED；服务提交
记录 Skill 与运行结果（记录器分别提交）；返回 run_id 和业务 data
异常：记录 failed；已提交的先前事务不能被本次回滚自动撤销
重放：当前无幂等保证；重复请求可能新增记录，先核对再重试
并发：无已证实的相同档案互斥锁或去重；并发策略待设计
后置：成功评分有结果记录；业务缺数时无结果；运行记录按实际提交状态查询
```

公式：货成本 = unit_cost × units_sold；平台费 = net_revenue × platform_fee_rate；总成本 = 货成本 + 平台费 + logistics_cost；毛利 = net_revenue − 货成本；经营利润 = net_revenue − 总成本；毛利率 = 毛利 / net_revenue（零收入为 null）。趋势截断 0–100；竞争分 `clip(100−competition_index×100,0,100)`；利润分将毛利率 0–0.6 映射 0–100；按有效维度权重平均。默认权重 0.35、0.35、0.30；阈值 75/55/40。未知成本且建议 PRODUCE 时顶层持久化建议改为 REVIEW，内部 score.recommendation 可能仍为 PRODUCE。内部使用 float，禁止把估算结果当财务精确结算。

## 9. 前端详细设计

路由 `/product-selection` 对应 `Index.vue`，页面读取档案列表和详情。`selectionApi` 负责档案、来源、事实、评审；`systemApi.runAgent` 用于评分并展示 run_id、技能及路径；`auth` Pinia store 控制可见权限。按钮禁用要求 `agent:selection` 和 `selection:manage`，服务端仍需独立鉴权。选择档案仅查询详情，不应隐式触发评分；`has_data=false` 显示原因。表单必填、loading、空状态和 API 错误处理按组件实际行为验收；全局请求拦截器和刷新 token 安全性须独立检查。没有证据证明客户端由 OpenAPI 自动生成。

## 10. 非功能设计

性能：P95、峰值并发、数据量、分页与压测环境待确认；当前档案列表无已确认分页契约。可用性：数据缺失显示业务原因，依赖故障显示错误，不虚构成功。扩展：多专家及持久化暂停为规划；不得跨线程共享 SQLAlchemy Session。缓存、统一限流、统一超时、幂等和重试未验证为已实现；安全重放需先设计幂等键。日志不得泄露 token、个人信息或敏感来源；Agent payload 落库带来脱敏和保留风险。认证/授权、org 隔离、SQL 参数化、XSS、CSRF、CORS、密钥管理和审计需逐项安全验证，不能仅凭设计文档声明通过。

## 11. 异常与错误处理设计

| 情形 | 当前行为/设计要求 | 检查点 |
|---|---|---|
| 无效请求 | Pydantic 通常返回 422 | 校验字段、前端提示 |
| 认证/权限 | 依赖及 Agent/Skill 检查，实际状态码按分支 | 无信息泄漏；403 映射需测试 |
| 无档案 | 直连 analyze ValueError→404；Agent 可能映射为 400 | 两入口差异 |
| 无事实/混币 | `has_data=false`，图可 SUCCESS | 不写评分、不显示成功评分 |
| 成本未知 | null 利润及 warning | 结果建议降级规则 |
| 数据库异常 | 图级/技能失败；先前提交可能保留 | 回滚边界、重试前核对 |
| 参数权重异常 | 目前没有完整约束 | 待设计，不编造已处理 |

## 12. 测试设计要点

单元：利润、截断、缺维度、阈值、权重传递、负值边界；接口：鉴权、来源、事实、混币及两个评分入口差异；集成：运行记录、独立提交、异常注入、跨组织；前端：档案切换无隐式评分、按钮权限、缺数提示；验收：真实来源、同币种事实可追溯，缺成本不造数、人工评审有记录。`tests/test_selection_skill_weights.py`、`tests/test_agents_flow.py`、`tests/test_phase6_graph_rag.py` 提供部分测试，覆盖率和本轮执行状态另核对；测试不能连接演示库。

## 13. 部署与配置说明

单库 `DATABASE_URL` 为 PostgreSQL；双库同时配置 `BUSINESS_DATABASE_URL`（MySQL）与 `ANALYTICS_DATABASE_URL`（PostgreSQL），路由按表归属。`SECRET_KEY`、CORS 和数据库凭据按环境注入，不使用默认生产密钥。FastAPI 使用 Uvicorn；实际命令、网络和端口按仓库部署配置。单库迁移用 Alembic，双库业务表需遵循双库 SQL 与归属文档；不要在生产自动 create_all。Docker/Nginx 使用仓库配置；GitLab/Jenkins/Harbor 的具体流程和环境需确认。测试库通过 `TEST_DATABASE_URL` 独立配置。

## 14. 假设与待确认项

1. 需求编号为文档内部追溯 ID；实际基线和四道门禁的责任人/冻结日期未提供。
2. 权重范围、额外键、总权重为零、成本来源排序/时间/币种及历史修订语义需业务确认。
3. 是否禁止自评、评审失败与审核状态机需确认；当前不假定 Skill 路径提供图级暂停。
4. 生产单库/双库、备份 RTO/RPO、分页规模、性能 SLA、幂等与并发方案需确认。
5. 数据中心→选品和销量预测→补货接口、版本、责任人及冻结点需跨组确认。
6. `selection-uml` 目录图形已由 PlantUML 1.2025.3 本地渲染 SVG 和 PNG；实际业务行为仍应结合代码和测试审查。
7. 全接口详细契约、各表生产实际 DDL、完整错误码和当前部署 OpenAPI 尚未逐项验证；本文只覆盖研究评分核心路径，不能宣称完成全项目详细设计。

## 15. 附录

### 15.1 图文件清单

所有源和渲染图均在 `docs/attachments/selection-uml/`，同名 `.puml`、`.svg`、`.png` 为一组；使用 PlantUML 1.2025.3 本地生成。

| 名称 | 图种 | 状态 | 关联章节 |
|---|---|---|---|
| `01-usecase` | 用例图 | 现状 | 第4节 |
| `02-class` | 类图 | 现状 | 第5.2节 |
| `03-sequence-score` | 评分成功及异常时序图 | 现状 | 第5.2节 |
| `04-sequence-review` | 评审时序图 | 现状 | 第5.3节 |
| `05-activity` | 评分活动图 | 现状 | 第5.3节 |
| `06-state` | 档案状态图 | 现状，不是严格状态机 | 第5.3节 |
| `07-component-current` | 五层组件图 | 现状 | 概要设计第4节 |
| `08-component-target` | 五层组件图 | 规划，未实现 | 概要设计第4节 |
| `09-deployment` | 部署图 | 逻辑示意，环境待确认 | 概要设计第9节 |
| `10-entity-relationship` | 实体关系图 | ORM 外键关系 | 本文第6.10节 |

### 15.2 接口清单

`POST /product-selection/profiles`；`GET /product-selection/profiles/{pid}`；`POST /product-selection/profiles/{pid}/sources`；`POST /product-selection/profiles/{pid}/facts`；`POST /agents/product_selection/runs`；`POST /product-selection/profiles/{pid}/analyze`；`POST /product-selection/profiles/{pid}/review`；`POST /product-selection/profit-calc`；`GET /agents/runs/{run_id}`。均以 `/api/v1` 为前缀。

### 15.3 数据表清单

`product_research_profiles`、`product_research_sources`、`product_weekly_facts`、`product_selection_results`、`product_reviews`、`product_test_decisions`、`agent_runs`、`agent_messages`、`skill_executions`。

### 15.4 错误码与术语

当前以 HTTP 400/403/404/422 和实际错误 detail 为主；尚无核验完成的全局业务错误码清单。术语见第1节。所有示例用于契约说明，不代表某个运行环境实际数据。
