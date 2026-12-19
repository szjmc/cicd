> 当前 Jenkins、k3s 及 Compose 部署请参考 [DEPLOY.md](DEPLOY.md)。下文旧版容器启动命令已停用。

# CrossBorder AI Hub · AI 跨境电商中枢平台

一个可启动、可登录、数据真实落库的企业级跨境电商 AI 中枢平台：**7 个智能体（Agent）+ 统一权限/多组织/审计/任务中心 + 完整前后端**。

> 说明：本项目为可运行工程实现，**不是原型稿**。所有页面数据均来自真实 API 与数据库；外部 AI 服务（LLM / 向量库 / ComfyUI）在未配置供应商时**不接入真实服务**，一律以 MOCK 适配器运行，并在接口返回、界面状态条、任务结果中**显式标注**。详见 [MOCK 与真实能力边界](#mock-与真实能力边界)。

---

## 1. 技术栈

| 层 | 选型 |
| --- | --- |
| 前端 | Vue 3.5 + TypeScript + Vite + Pinia + Vue Router + Axios + Element Plus + ECharts |
| 后端 | Python 3.11+ / FastAPI + Pydantic V2 + SQLAlchemy 2.x + Alembic |
| 数据库 | **PostgreSQL 16**（唯一业务库；docker-compose 内置或托管实例，Alembic 管理迁移） |
| 基础设施 | PostgreSQL 16（默认）、Redis、Milvus（向量检索，可选）、**MinIO（唯一对象存储）**、Outbox Worker、Uvicorn、HTTPX、Pytest |
| AI | **LangGraph** 编排 + RAG（解析/切片/Embedding/检索/事实回查）；LLM / Embedding / 向量库 / ComfyUI 全部适配器化，仅由环境变量配置 |
| Agent 运行时 | **LangGraph 1.2.22**：每个 Agent 一个 `StateGraph`（节点 = Skill，边 = 条件路由），运行/消息/Skill 执行三表落库 |
| 交付 | Dockerfile（FE+BE）、docker-compose、Nginx、Alembic 迁移、健康检查、部署文档 |

## 2. 快速开始

### 2.1 本机（PostgreSQL，3 条命令）

> 先准备 PostgreSQL：`docker compose up -d db`、本机已装的 PG 实例、或托管库均可，然后把 `backend/.env` 的 `DATABASE_URL` 指向它。

```bash
# 后端
cd backend && pip install -r requirements.txt
cp .env.example .env                        # DATABASE_URL 指向 PostgreSQL
alembic upgrade head
python -m scripts.seed                     # 演示组织 + MOCK 业务数据（8 商品/16 SKU/1111 订单）
uvicorn app.main:app --reload --port 8000   # OpenAPI: http://127.0.0.1:8000/docs

# 前端（新终端）
cd frontend && npm install && npm run dev   # http://127.0.0.1:5173
```

### 2.2 Docker Compose（PostgreSQL + MySQL + Redis + MinIO + 前后端；Milvus 可选）

```bash
cp .env.example .env       # 修改 POSTGRES_PASSWORD / SECRET_KEY
docker compose up -d --build
docker compose exec backend python -m scripts.seed
# 前端 http://localhost:8080 ，后端 http://localhost:8000/api/v1/health
```

### 2.3 演示账号（演示组织 `DEMO_ORG`）

| 用户名 | 密码 | 角色 | 典型可见范围 |
| --- | --- | --- | --- |
| admin | admin123456 | SUPER_ADMIN | 全部组织、全部功能 |
| orgadmin | orgadmin123 | ORG_ADMIN | 本组织全部 + 审批 |
| operator | operator123 | OPERATOR | 商品/订单/库存/任务 |
| cs_agent | cs_agent123 | CUSTOMER_SERVICE | M1 客服（无审批权） |
| analyst | analyst123 | DATA_ANALYST | M2/M3 BI 与问数 |
| purchaser | purchaser123 | PURCHASER | M4/M5/M6 选品-预测-补货 |
| viewer | viewer123 | VIEWER | 只读 |

> 也可用 `DEMO_ORG_2 / admin / admin123456` 验证**跨组织隔离**：两个组织数据互不可见。

### 2.4 全模块模拟数据（每模块 ≥100 条，可直接执行的 SQL）

`backend/seed/` 下有三份 SQL，都由 `scripts/gen_mock_sql.py`（seed=20261118）生成，
区别只在 `--split` 参数：单库出全量、双库按表归属切成两份，**表集互补、互不重叠**：

| 文件 | 适用模式 | 表数 / 行数 | 方言 |
| --- | --- | ---: | --- |
| `seed/模拟数据.sql` | **单库**（默认，全部表在一个 PostgreSQL） | 119 表 / 84,933 行 | PostgreSQL |
| `seed/mysql-业务主库-模拟数据.sql` | **双库**·业务侧 | 107 表 / 53,011 行 | MySQL（反引号、`AUTO_INCREMENT`、`SET FOREIGN_KEY_CHECKS=0`） |
| `seed/postgresql-分析库-模拟数据.sql` | **双库**·分析侧 | 12 表 / 33,522 行 | PostgreSQL（`RESTART IDENTITY CASCADE`、`setval`） |

`107 + 12 = 119`，即两份双库种子正好是单库版按表归属切开的结果；**逐表行数完全相同**，
唯一差异是 `outbox_events`（单库 800 行 vs 双库 2,400 行）——MySQL 侧由 `link_outbox_to_orders()`
改写成「一单一事件 `order.created`」，好让同步链路有真实增量可消费（幂等键 `order.created:<id>`）。

⚠️ 三份文件的主键与业务单号（如 `MOCK-ORD-000001`）一致，但**金额、时间戳等随机字段并不逐值相同**
（生成器历次演进新增了成本/风险等表，随机流顺序随之改变）。所以：**不要拿两份种子互相对账**，
对账只在同一套已灌好的库内跑（`sync_analytics.py --reconcile`）。

导入命令与顺序见 [`docs/部署文档.md`](docs/部署文档.md)：单库用 §2.1「路径 A」，
双库用 §2.2「路径 B」（MySQL 走 `mysql` 客户端、PG 走 `scripts/import_mock_sql.py`）。

按业务量铺开：订单 2400 / 订单明细 7200 / 日销流水 24000 / 库存流水 3600 / 预测任务与批次各 740 /
预测结果 3700 / 补货明细 1500 / 客服消息 2000 / Agent 消息 1600 / 任务日志 1500 …

```bash
# 1) 建议单独建演示库，避免覆盖开发库
createdb -h 127.0.0.1 -p 5433 crossborder_demo          # 或用任意 PG 客户端建库
cd backend
DATABASE_URL="postgresql://postgres@127.0.0.1:5433/crossborder_demo" alembic upgrade head

# 2) 导入（逐条提交，462 条 INSERT 覆盖 119 张表；失败会打印出错语句）
DB_URL="postgresql://postgres@127.0.0.1:5433/crossborder_demo" \
  python3 scripts/import_mock_sql.py

# 3) 用演示库启动后端
DATABASE_URL="postgresql+psycopg2://postgres@127.0.0.1:5433/crossborder_demo" \
  uvicorn app.main:app --port 8000
```

- **⚠️ 脚本开头是 `TRUNCATE ... RESTART IDENTITY CASCADE`，会清空目标库全部业务表**，只对演示/测试库执行。
- 想改数据口径？`PYTHONPATH=. python3 scripts/gen_mock_sql.py --db-url <库地址>` 重新生成（`SEED=20261118` 可复现）。
- 全部数据标注为 **MOCK**，口令统一 `admin123456`，**不得当作生产业务结论**；配置类表天然少行（`permissions` 36、`forecast_model_definitions` 16、`organizations` 12、`roles` 8、`bi_metric_definitions` 6），其余表均 ≥100 行。
- 实测（2026-11-18，当轮口径）：导入后 86 张表 **77,952 行**；`POST /api/v1/replenishment/preview`（SMART）返回建议量 400 / 金额 5,644 USD，`POST /api/v1/replenishment/plans` 提交成功，自审被 `SEGREGATION_OF_DUTY` 拦截。
- 现状（2026-11-19）：默认仍是单库；双库已实测通过 **116 项**（routing 14 + B1 10 + B2 16 + B3 18 + B4 18 + B5 19 + B6 21），详见 [`docs/双库模式实现现状核查.md`](docs/双库模式实现现状核查.md)。
- 演示库体量大：单 SKU 的预测任务（`POST /api/v1/forecasts/tasks`）仍是毫秒级，但 legacy 全量重训接口（`POST /api/v1/sales-forecast/runs`，一次训练主组织全部有历史 SKU）实测 2.5–4 分钟，`scripts/smoke_test.py` 该检查项 60s 超时会中断——冒烟请在 `python -m scripts.seed` 的小数据集上跑（174/174 通过）。

### 2.5 数据存储划分（双库模式，可选）

默认仍是**单库模式**（全部表在一个 PostgreSQL），开箱即用。要按生产口径拆成
「MySQL 业务主库 + PostgreSQL 分析库」，只需填两个环境变量：

```bash
# backend/.env
BUSINESS_DATABASE_URL=mysql+pymysql://cb:***@127.0.0.1:3307/crossborder_biz   # 业务主库（权威来源）
ANALYTICS_DATABASE_URL=postgresql+psycopg2://postgres@127.0.0.1:5433/crossborder_analytics
```

- 建表：`backend/sql/mysql/01_business_schema.sql`（**107 张**，240 外键、244 显式索引 + 19 唯一键、**92 个 DECIMAL 金额列**）、`backend/sql/postgresql/01_analytics_schema.sql` + `02_analytics_facts.sql`（12 + 7 张）
- 数据：`python3 scripts/gen_mock_sql.py --split mysql|postgres` 生成两侧 MOCK 数据
- 同步：`python3 scripts/sync_analytics.py --all`（Outbox 增量 + 全量回填 + 对账）
- **路由**：配好两个 URL 后，`get_db()` 会自动返回按表归属分流的会话（`RoutingSession`），业务代码零改动；后台线程与脚本请用 `new_session()`。边界：不可跨库单条 JOIN、无 2PC、原生 `text()` 默认走业务库
- 归属核对（先跑这个，只要两个库可达，不需要种子）：`python3 scripts/verify_split_routing.py`（**14 项**，验证表归属一致 + 语句真的落到对应库 + 缺表检测）
- 归属核对（需要种好的库 + 双库 API）：`python3 scripts/verify_split_mode.py --base http://127.0.0.1:8002`（B1，10 项）
  / `python3 scripts/verify_split_b2.py --base http://127.0.0.1:8000`（B2 商品/SKU/供应商，16 项）
  / `python3 scripts/verify_split_b3.py --phase http` + `--phase sync`（B3 订单/Outbox/同步链路，7 + 11 项）
  / `python3 scripts/verify_split_b4.py --base http://127.0.0.1:8000`（B4 预测/补货，18 项）
  / `python3 scripts/verify_split_b5.py --base http://127.0.0.1:8000`（B5 BI/看板/Agent，19 项）
  / `python3 scripts/verify_split_b6.py --base http://127.0.0.1:8000`（B6 客服/内容/知识库/存储，21 项）
  / `python3 scripts/seed_selection.py && python3 scripts/verify_selection.py`（选品工作台，32 项）
> ⚠️ 跑 `pytest` 前务必设置 `TEST_DATABASE_URL`（指向 `crossborder_test`）：
> `tests/conftest.py` 会 `drop_all()` 建表，缺省会连 `DATABASE_URL` 把演示库清空。
> 重建顺序：`seed.py --force`（会 drop 全表）→ `seed_selection.py` → `seed_env_dynamics.py`。

- 动态经营环境（本轮新增）：`python3 scripts/seed_env_dynamics.py` → `python3 scripts/verify_env_dynamics.py`（32 项）
  / `pytest tests/test_env_dynamics.py -q`（13 项）；页面 `M4 商品选品 → 动态经营环境`（`/product-selection/env`）
- **D1–D7 动态成本与风险决策（数据库迁移，阶段 2）**：
  `cd backend && export DATABASE_URL="postgresql+psycopg2://postgres@127.0.0.1:5433/crossborder"`
  → `python3 -m alembic stamp 7b1c9a24d6f1`（历史库无 `alembic_version`，先打基线）
  → `python3 -m alembic upgrade head`（103 → 120 表，只增不删）
  → `python3 -m scripts.sync_d1d7_rbac`（补 14 权限码 + 6 角色 + 6 演示账号，可重复执行）
  → `python3 -m scripts.seed_cost_control`（初始化 D3 可信度阈值 + D5 四情景默认参数，幂等；之后在界面改）
  验证：`TEST_DATABASE_URL=...crossborder_test python3 -m pytest tests/test_d3_credibility.py tests/test_recalc_engine.py tests/test_d1_risk_event.py tests/test_d2_duty.py tests/test_d4_quote.py tests/test_d5_scenario.py tests/test_d6_rd.py tests/test_d7_fx.py -q`（126 passed）
  （D3 13 / 重算 10 / D1 16 / D2 16 / D4 13 / D5 15 / D6 19 / D7 23）
  详见 [`docs/D1-D7-数据库变更.md`](docs/D1-D7-数据库变更.md)。
  新演示账号（密码见文档）：`risk_owner` / `quote_owner` / `customs_owner` / `finance_owner` / `selection_owner` / `ops_user`
- 界面实拍（不是原型图）：`cd frontend && node scripts/probe-workbench.mjs` → 登录后截图到
  `docs/截图/选品工作台-{实际界面,待确认区,商品详情}.png`，并断言侧栏入口 / 三区 / 卡片数 / 缩略图出图数
- 本沙箱没有 MySQL 8.0 二进制源，**双库模式起不来**：用单库 PostgreSQL 跑通全部功能，命令见
  [`docs/测试报告.md`](docs/测试报告.md) §10.1（`initdb -E UTF8` + `DATABASE_URL=postgresql+psycopg2://...` 前缀即可）
- 表归属以 `backend/app/infrastructure/database/table_ownership.py` 为准，详见 [`docs/数据存储划分与数据同步.md`](docs/数据存储划分与数据同步.md)

## 3. 功能矩阵

| 模块 | 能力 | 页面 |
| --- | --- | --- |
| 基础数据 | SKU 管理（全量+筛选+毛利率+新建）、供应商与产能（交期/MOQ/整箱/月产能/保质期 + 供货关系维护）、仓库管理（容量/区域/默认仓 + 在库分布）、MinIO 文件管理（上传/下载/**哈希回验**/删除/访问日志/孤儿清理） | SKU 管理、供应商、仓库、文件与存储 |
| 公共平台 | JWT（access+refresh）、登录日志、改密、用户启停；多组织（服务端上下文，前端传参被忽略）；RBAC（菜单/页面/API/按钮/数据/Agent/审批）；统一 `{code,message,data,request_id}` 响应；分页/筛选/排序；幂等；审计；文件上传下载（带权限校验）；健康检查；异步任务中心（进度/状态/重试/取消/日志/结果） | 登录、任务中心、用户、角色、审计、服务状态 |
| Agent 运行时 + RAG | 7 个 Agent 全部由 **LangGraph `StateGraph`** 驱动（`guard → plan → route ⇄ step_i_<skill> → finalize/failed`）；每次运行落 `agent_runs / agent_messages / skill_executions`，`GET /agents/runs/{id}` 可回放节点链、Skill 参数与耗时；RAG 全链路 **MinIO 原文 → 解析（8 种格式）→ 句界滑窗切片 → 256 维 Embedding → 向量库（`kb_<id>`）→ 检索 + 事实回查**；解析失败绝不索引空文档 | **Agent 运行记录**、**RAG 知识库** |
| M1 智能客服 | 工作台、会话、RAG 商品问答（检索后回查 PostgreSQL 事实校验）、翻译、AI 草稿**待人工确认**、工单+审批、发送状态 `UNKNOWN` 如实返回、Amazon 走邮件中转（非完整收件箱） | 客服工作台、商品知识库、售后工单与统计 |
| M2 BI 驾驶舱设计 | 拖拽式布局、自然语言编排、草稿/发布分离、布局快照版本、单卡独立查询、最多 4 卡并发 | 驾驶舱列表/设计器/展示页 |
| M3 自然语言问数 | `parse_question` / `recognize_intent` / `plan_query` / `answer_query` / `recall` / `remember`；BiDAO 只读、指标口径字典、SQL 只读校验（表白名单+单语句+函数黑名单）、自动组织隔离谓词、禁止跨币种求和 | 智能问数、查询追踪 |
| M4 商品选品 | **选品工作台（v2）**：采集入库 → 参数筛选 → AI 初筛 → 1688 核价 → FBM/FBA 利润测算（缺项不判定）→ 商标/专利线索 → 三区（候选/待确认/已排除）+ 决策留痕；另有旧版研究档案与权重打分 | 选品工作台 `/product-selection/workbench`、选品分析 `/product-selection` |
| M5 销量预测 | **回测与多模型对比**（候选算法指标表 + 选型理由 + 历史/预测/区间图 + 数据质量）；7/14/30 天；MA / ES / Croston / Prophet / LightGBM / XGBoost；WAPE/MAE/RMSE/MAPE/Bias；模型版本与输入区间记录；留出集回测 | 预测工作台、模型管理、结果与评估 |
| M6 智能补货 | **引擎化**：`IP / SS = Z·σd·√L / ROP / S = D_prot + SS / Q` 公式集中且有单测；7 类约束按序收敛（MOQ → 整箱 → 产能 → 预算风险优先截断 → 仓位 → 保质期 → 调拨）；批量试算；`SMART` 必须引用成功预测否则 `FORECAST_REQUIRED`，预测过旧/周期不足只告警（`STALE_FORECAST` / `HORIZON_SHORT`）；幂等键 + 状态幂等；审批人≠提交人（403 `SEGREGATION_OF_DUTY`）；9 态状态机（`DRAFT→READY_FOR_REVIEW→APPROVED|REJECTED→EXECUTING→PURCHASE_ORDERED→INSPECTED→SHIPPED`）；PO/发货凭证必填；每阶段快照 `input_hash` + 可复现校验 | 补货总览、发起补货、**智能补货引擎**、补货计划、审批中心、采购履约 |
| M7 内容创作 | Listing/标题/描述/关键词/翻译/营销文案/图片提示词/图片/视频（ComfyUI）；工作流管理；产出物必须真实存在；合规初筛 + 人工审核；**生成 ≠ 发布 ≠ 合规通过** | 内容创作、素材库、ComfyUI 工作流、合规与审核 |
| M8 全球商品数据中心 | **四条通道 + 四层流水线**：文件导入（多 Sheet xlsx / 多编码 csv / json，安全检查、自动映射、查重、脏行下载、修正重跑）、平台 API 连接器（凭据 Fernet 加密、掩码回显；无官方 API 的平台一律 `UNSUPPORTED` + 403/BLOCKED）、企业库只读连接、公开页面采集（强制合规说明 / 尊重 robots / 禁绕过验证码）；标准化 → 清洗 → 质量六维 → 统一商品资产，全链路血缘可回溯；**可下载导入模板**（13 列标准字段 + 说明页，下完直接填）；**合规采集脚本** `scripts/crawlers`（robots 闸门 / 限速 / 不绕验证码，抓不到记 FETCH_FAILED 不填 0）；弱信号同款映射只能人工确认 | 数据中心总览、国内/国外数据池、数据集与版本、文件导入、API 连接器、爬虫采集、企业库连接、数据标准、数据清洗、商品资产、数据质量、数据血缘、数据权限（**14 页**） |

## 4. 目录结构

```
backend/
  app/
    api/v1/        # 路由层（只做校验与编排，业务在 services/agents）
    agents/        # 7 个 Agent：customer_service / business_intelligence / dashboard /
                   #   product_selection / sales_forecast / replenishment / content_generation
    agents/graph/  # 阶段六：LangGraph 运行时（state / plans / persistence / runtime）
    core/          # 配置、安全、异常、依赖注入
    infrastructure/# database / redis / vector_store / llm / storage / external(comfyui)
    models/        # 86 张表的 ORM 定义（+ skus 兼容视图）
    services/      # 审计、认证、任务中心、种子数据、RAG（解析/切片/检索/事实回查）
    skills/        # 26 个可被 Agent 编排的 Skill（图节点）
    middleware/    # 请求上下文（request_id / 计时 / 访问日志）
  alembic/         # 迁移（8 个 revision，head=7b1c9a24d6f1）
  scripts/         # seed.py（初始化）、smoke_test.py（174 项接口校验）、run_worker.py、
                   #   fx_poll.py（D7 汇率定时取数，可挂 cron）、verify_fx.py（D7 验收 32 项）、
                   #   validate_deploy.py（43 项部署静态校验）、probe_degradation.py（6 场景降级探针）
  tests/           # 372 个 pytest 用例（含跨模块集成链路 test_integration_chain.py、系统管理写接口 test_system_admin.py）
frontend/
  src/
    api/           # axios 封装（注入 token、单飞刷新、响应解包、错误归一）
    components/    # PageHeader/StatTile/EChart/StatusTag/AiNotice/EmptyState/FileImage
                   #   + 阶段七 DataTable/MetricCompare/ForecastChart/TaskProgress
    layouts/       # MainLayout（暗色分组侧栏 + 顶栏 + 权限过滤）
    stores/        # auth / app
    views/         # 43 条路由页面（含阶段七 供应商/仓库/SKU/文件/回测对比；阶段三「成本与风险」7 页）
    styles/        # 设计令牌 + 响应式
  scripts/         # ui_smoke.mjs（Playwright 53 项 UI 校验）、ui_cost_center.mjs（成本与风险 7 页 36 项）、
                   #   shot-phase6/7.mjs、screenshots.mjs
nginx/  docker-compose.yml  .env.example  docs/
```

## 5. 验证状态（本次运行实测）

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 后端单测 + 流程测试 | `cd backend && TEST_DATABASE_URL=postgresql+psycopg2://postgres@127.0.0.1:5433/crossborder_test pytest -q` | **404 passed / 1 skipped / 101s**（含 LangGraph+RAG 25、补货算法 23、补货 API 23、预测算法 24、预测 API 10、供给链 16、文件通道 8、存储契约 13、Outbox 10、跨模块集成链路 5、系统管理写接口 8、**D1–D7 阶段 3 共 126**、**M8 数据中心 23 + 采集脚本 9**） |
| D7 汇率验收 | `python scripts/verify_fx.py` | **32/32 checks passed**（真实行情 `open.er-api.com`，非模拟值） |
| 接口端到端 | `python scripts/smoke_test.py` | **174/174 checks passed**（可重复运行） |
| 数据库迁移 | `alembic upgrade head`（空库，PostgreSQL 17.11） | head=**`856791db537e`**（13 个迁移，含金额定点化两批 + M8 的 29 张 `dh_*`；可 `downgrade -1` 往返）；与双库 DDL 一致校对见 `validate_deploy.py` |
| 前端类型检查 | `npm run typecheck` | 通过（vue-tsc 0 error，≥4 GB 环境执行） |
| M8 前端类型检查（作用域） | `npm run typecheck:datahub` | 通过（14 页 + api + router + menu，16 s） |
| M8 前端 14 页浏览器实跑 | `node tools/shot_datahub.js` | **14/14 页**无 pageerror / 无 ≥400 响应 |
| M8 导入模板 | `tools/check_template_ui.js` | 下载模板（7651 B，保存名「商品导入模板.xlsx」）+ 模板说明抽屉 13 列 + 爬虫脚本抽屉，0 console error |
| M8 真实采集 | `python -m scripts.crawlers.runner --target books --pages 2 --limit 10 --post …` | **16/16 页 OBSERVED** 回传入库（数据集 +16 行、统一商品 9→25、价格历史 +16 条）；Amazon 返回 503 记 `FETCH_FAILED` 不造数 |
| 前端生产构建 | `npm run build:only` | 成功 |
| UI 真实浏览器 | `node scripts/ui_smoke.mjs` | **53/53 PASS**（43 条路由渲染 + 登录 + 问数 + 补货试算 + 补货引擎页 + Agent 运行记录 + RAG 知识库 + SKU 筛选 + 供应商约束 + 存储哈希校验 + 回测多模型对比 + 零 console 错误） |
| 阶段三成本与风险页 | `node scripts/ui_cost_center.mjs` | **ALL PASS（36 项）**：7 页真实渲染 + 汇率取数/影响预览 + 关税计税 + 四情景模拟 + 摊销期次 + 阈值试算 + 重算详情抽屉 |
| 部署静态校验 | `cd backend && python scripts/validate_deploy.py` | **43 PASS / 2 WARN / 0 FAIL**（compose 9 服务 + 7 卷（Milvus/etcd 在 `profile=milvus` 里，默认不启动）、依赖条件与 healthcheck 对应、环境变量名对齐 `Settings`、Dockerfile/nginx、alembic 单一 head、DDL 与 ORM 表集合一致） |
| 未配置能力诚实降级 | `cd backend && python scripts/probe_degradation.py` | **6/6 场景**（LLM 无 key→503、MinIO 不可达→上传 503、Milvus 不可达→`production_ready=false`、Redis→`redis_backend=memory` 可见、DB→fail-fast） |
| Worker 真实消费 | `python -m scripts.run_worker --once` | 事件 `PENDING`→`DONE`，下游聚合 144 行；`/ready` 的 `outbox.done` 与 `worker.last_drain` 同步前进 |
| PG 方言 DDL 生成校验 | `DATABASE_URL=postgresql+psycopg2://u:p@localhost:5432/x alembic upgrade head --sql` | 退出码 0，**2407 行**（87 CREATE TABLE / 286 索引 / 28 ALTER / 1 视图 `skus`）——与 ORM 表集合完全一致，可直接用于 `alembic upgrade head` |

复现方式与截图见 [`docs/测试报告.md`](docs/测试报告.md)。

## 6. MOCK 与真实能力边界

| 能力 | 当前状态 | 判定依据（接口可查） |
| --- | --- | --- |
| 业务数据（商品/订单/库存/工单等） | **真实落库**，示例记录标注 `data_source=MOCK` | 每条记录带 `data_source` 字段 |
| 数据库读写、权限、组织隔离、审计、任务 | **完全真实** | 单测与 174 项 smoke 覆盖 |
| 可观测性（worker 存活 / 依赖降级） | **真实**：`/ready` 报 outbox 积压与 worker 心跳（`stale`），`/health` 报 `redis_backend`、LLM `effective_provider`、向量 `production_ready` | `GET /api/v1/ready`、`GET /api/v1/health` |
| LLM 生成（Listing/草稿/意图解析兜底） | **MOCK 适配器**（确定性模板），响应含 `mock: true` | `GET /api/v1/service-status` |
| Embedding / 向量检索 | 本地 256 维哈希向量 + `vector_embeddings` 表代替 Milvus，**已标注非生产** | `GET /api/v1/knowledge/stats` → `vector_provider=local, production_ready=false` |
| ComfyUI 图片/视频 | 未配置：图片生成**真实本地 PLACEHOLDER PNG**（明确标注非 AI 结果），视频返回 `NOT_CONFIGURED` | `POST /content-generation/image` 返回 `generation_params.mode` |
| 对象存储 | `MinIOStorageAdapter` 为唯一生产实现（分片 / 预签名 / 哈希校验）；未配置凭证时接口明确返回 `production=false` 与原因，不静默降级 | `GET /api/v1/storage/status` |
| Amazon 消息收发 | 邮件中转接口，非完整站内收件箱 | 会话 `channel` 字段 |
| M8 公开页面采集（真实脚本） | **真实抓取**：`scripts/crawlers` 现场抓公开页面（robots 允许且限速），抓不到记 `FETCH_FAILED/BLOCKED`；沙箱内「沙箱回放」仍用本地快照 | `GET /datahub/crawl-tasks/{id}/records` 的 `quality_flags.adapter` / `value_state` |
| M8 平台 API 同步 / 沙箱回放 | **MOCK 适配器**（结构与真实一致，保留 `url`/`raw_values`/`observed_at`）；真实接入需平台凭据与商务授权；无开放 API 的平台一律 `UNSUPPORTED`，不造假数据 | `GET /api/v1/datahub/connectors`、`/crawl-tasks/{id}/records` |
| Agent 运行时 | **真实**：LangGraph `StateGraph` 编译执行，运行/消息/Skill 三表落库 | `GET /api/v1/agents/graphs`、`GET /api/v1/agents/runs/{id}` |

切换真实服务只需设置环境变量（`LLM_PROVIDER/LLM_API_KEY`、`VECTOR_STORE_PROVIDER=milvus`、`COMFYUI_ENABLED=true`），**无需改代码**。

**Milvus 默认不启动**：`docker compose up -d` 不会拉起 Milvus/etcd（省 1–2 GB 内存）；
需要生产口径向量检索时用 `docker compose --profile milvus up -d` 并设 `VECTOR_STORE_PROVIDER=milvus`。
未启用时向量检索自动降级到本地哈希向量，`/api/v1/service-status` 的 `vector_store` 会写明
`provider=local / degraded=true / production_ready=false`，所以接口不会"假装"是生产实现。

## 7. 文档索引

> **命名口径（2026-11-18）**：`docs/` 下的文档文件名、阶段目录名、证据文件名已**全部改为中文**；**根目录 `README.md` 保留英文名**（GitHub / 各类工具默认入口约定），正文仍为中文。旧名 → 新名对照表见 [`docs/产品文档/00-文档索引.md`](docs/产品文档/00-文档索引.md) §6。后端 `backend/` 下 180 个 Python 文件的注释与 docstring 也已中文化（代码逻辑、标识符、枚举值、`# noqa` / `# pragma: no cover` 指令保持原文）。

- [`docs/部署文档.md`](docs/部署文档.md) — 部署、环境变量、迁移、备份、监控
- [`docs/数据模型关系.md`](docs/数据模型关系.md) — 11 个业务域 ER 图与租户约束（含阶段六 Agent 运行时与 RAG 域）
- [`docs/数据存储划分与数据同步.md`](docs/数据存储划分与数据同步.md) — **五库分工（MySQL 业务主库 / PostgreSQL 分析库 / Redis / Milvus / MinIO）、119 张表逐表归属、Outbox→ETL 同步链路与幂等/重试/监控/对账/追溯方案（含实测记录）**
- [`docs/接口文档.md`](docs/接口文档.md) — 接口清单（263 路径 / 308 操作）与响应约定
- [`docs/阶段八/M8-全球商品数据中心-实现说明.md`](docs/阶段八/M8-全球商品数据中心-实现说明.md) — **M8 交付说明（14 页 / 45 接口 / 29 张表 / 四条通道 / 四层流水线 / 质量六维 / 合规边界 / 验证证据）**
- [`docs/测试报告.md`](docs/测试报告.md) — 测试报告与验收对照
- [`docs/需求实现-选品阶段.md`](docs/需求实现-选品阶段.md) — **选品阶段需求逐条实现说明**（DQ/DT/SE/SO/PR/LG/IP 对照、8 张新表、三区状态机、19 个接口、5 张原型图、32/32 验收）
- [`docs/测试用例.md`](docs/测试用例.md) — **完整测试用例集（401 条 × 11 个维度 + 197 个接口覆盖矩阵）**，配套可筛选清单 [`docs/测试用例清单.xlsx`](docs/测试用例清单.xlsx)
- [`docs/阶段报告汇总.md`](docs/阶段报告汇总.md) — 各阶段自检报告
- [`docs/D1-D7-审查与改造计划.md`](docs/D1-D7-审查与改造计划.md) — **D1–D7 阶段 1 现状审查**（逐条判定已实现/部分/未实现 + 证据行号 + 改造计划 + 5 项决策）
- [`docs/D1-D7-实现说明.md`](docs/D1-D7-实现说明.md) — **D1–D7 阶段 3 实现说明**（D3 阈值配置化、D1 事件状态机与审批、统一重算引擎、D2 关税、D4 报价偏离、D5 四情景、D6 研发摊销、D7 汇率波动重算；63 个新接口、实测数据、已修缺陷）
- [`docs/D1-D7-数据库变更.md`](docs/D1-D7-数据库变更.md) — **D1–D7 阶段 2 迁移说明**（16 张新表、23 个新列、回填规则、回滚、RBAC 与实测结果）
- [`docs/D1-D7-交付审查.md`](docs/D1-D7-交付审查.md) — **D1–D7 阶段 7 交付审查**（13 项交付物、实现/未实现清单、部署升级与回滚、最终验收 10 问逐条作答带证据）
- [`docs/D1-D7-图示/`](docs/D1-D7-图示/) — **3 张矢量图**：[业务流程图](docs/D1-D7-图示/01-业务流程图.svg)、[统一重算时序图](docs/D1-D7-图示/02-重算时序图.svg)、[审批流图](docs/D1-D7-图示/03-审批流图.svg)（SVG，浏览器直接看，缩放不糊）
- [`docs/待确认问题.md`](docs/待确认问题.md) — 待业务确认项与已知限制
- [`docs/产品文档/00-文档索引.md`](docs/产品文档/00-文档索引.md) — **产品文档包（中文命名）**：需求分析、PRD、可交互原型图、用户故事与用例、信息架构与权限矩阵、验收标准与测试对照
- [`docs/产品文档/07-飞书多维表格生成提示词.md`](docs/产品文档/07-飞书多维表格生成提示词.md) — 项目 0→1 全流程 WBS 提示词 + 可导入任务清单（128 条 / 2 周 / 80 人日）
- [`docs/产品文档/08-原型图生成提示词.md`](docs/产品文档/08-原型图生成提示词.md) — 全模块 48 页原型生成提示词（含设计 token、逐页清单、验收自检）
- [`docs/阶段八/阶段八报告.md`](docs/阶段八/阶段八报告.md) — 测试与部署阶段报告（含证据快照 `docs/阶段八/证据/`）
- **重构阶段文档**：`docs/阶段一/`（差距分析、架构、ER、算法与补货设计、实施计划、决策记录）、`docs/阶段二/阶段二报告.md`（基础设施阶段报告）、`docs/阶段三/阶段三报告.md`（核心业务阶段报告）、`docs/阶段四/阶段四报告.md`（预测算法阶段报告）、`docs/阶段五/阶段五报告.md`（智能补货阶段报告）、`docs/阶段六/阶段六报告.md`（LangGraph 运行时 + RAG 知识库阶段报告）、`docs/阶段七/阶段七报告.md`（前端补全阶段报告）、`docs/阶段八/阶段八报告.md`（测试与部署阶段报告）

