# Amazon 本地调研命令行方案

仅用于本地技术调研学习。禁止未经许可的批量采集、商用或线上对外服务；遵守 Amazon 当前 robots.txt、用户协议和适用法律。不得登录、绕验证码、轮换代理规避限制或无穷重试。单页遇 403、429、503、验证码或 robots 禁止立即停止该页，不重试。串联任务遇单个 ASIN 的风控时记录失败并跳过；搜索页失败则无法获得种子，任务结束。代理仅为明确获准的网络出口配置，并非规避限制的手段。

此工作区未发现用户所称的独立 amazonCrawler 项目；这里新建独立模块，不改现有 `scripts/crawlers`。详情页记录写独立 PostgreSQL 表 `amazon_product_snapshot`，**不会自动写入数据中心或选品工作台**；两者是不同采集方案。单独的搜索及 offers 命令只输出 JSON；串联任务会将这些来源的非空字段合并到快照。商品页只提供观测时的当前价格，每日 upsert 只能累积开始运行后的历史，不能还原过去的价格。数据抓不到时绝不生成记录。

## 安装与配置

```bash
cd backend/amazonCrawler
python -m pip install -r requirements.txt
# 请事先创建 amz_crawler 数据库并赋予最小权限；不要提交密码。
export AMZ_DATABASE_URL='postgresql+psycopg2://用户名:密码@数据库主机:5432/amz_crawler'
# 可选；无代理时不设置。socks5h/http/https 可选，按已获授权的网络出口配置。
export PROXY_URL='socks5h://代理主机:端口'
python main.py init-db
```

`AMZ_DATABASE_URL` 必填；`PROXY_URL` 可选，不写入日志。默认同域串行随机间隔 2–5 秒，robots 请求也计入限速，`--min-delay` 不能低于 2；默认超时 25 秒。数据库和账号不是脚本自动创建的。`init-db` 只创建缺失表，**不会迁移已有表**：若已有 `amazon_product_snapshot`，必须先核对表的列类型、字段及 `(asin,snapshot_date)` 唯一约束与 `db.py` 一致；未知旧表不得覆盖。日期使用执行进程的本地日期；跨时区部署前须约定日期边界。`pdp` 使用 PostgreSQL 原子 `ON CONFLICT` 同日覆盖，空字段为 null，失败页不写库。数据结构不同的既有项目须先做迁移评估。

## 调用

```bash
python main.py pdp --asin B09G9FPHY6
python main.py search --keyword bluetooth headphone --page 1
python main.py offers --asin B09G9FPHY6
python main.py pdp --asin B09G9FPHY6 --min-delay 3 --max-delay 5 --timeout 25
# 显式备份并迁移旧快照表后，串行调用
python main.py run --keyword bluetooth headphone --page 1 --limit 3 --with-offers

### 新增采集策略

> **两种返回形态**：不传 `--category` 时返回的是**类目索引**（有哪些榜单可抓：
> `slug`/`label`/`url`），传了 `--category` 才返回**榜单条目**
> （`rank`/`asin`/`title`/`price`/`rating`/`review_count`）。两者字段完全不同，
> 混用会渲染出「全是空列」的表。接口用 `mode` 字段自报形态
> （`CATEGORY_INDEX` / `BESTSELLERS`），类目索引**不写入观测**。

```bash
# 畅销榜（Best Sellers）：类目 slug 留空则返回可抓的类目索引
python main.py bestsellers --category electronics --limit 50
python main.py bestsellers

# 热门畅销词（自然流量词）：抓搜索页「相关搜索」区块
python main.py keywords --seed "wireless earbuds" "bluetooth speaker"
```

> 两种入口等价：`python main.py ...`（在 `amazonCrawler/` 目录下）与
> `python -m amazonCrawler.cli ...`（在仓库根目录）。

**robots 与合规边界**（已用 `urllib.robotparser` 逐一核验）：

| 端点 | robots | 用途 |
| --- | --- | --- |
| `/gp/bestsellers/<category>/` | 允许 | 畅销榜 |
| `/gp/bestsellers/` | 允许 | 类目索引 |
| `/s?k=<keyword>` | 允许 | 相关搜索 → 自然流量词 |
| `completion.amazon.com` 联想词接口 | **Disallow: /** | **不提供入口** |

**软限流**：站点在请求过密时会返回 **HTTP 200 + 约 2KB 的截断壳页**（不含任何榜单/搜索内容）。
这不是「页面上没有数据」，而是「没真正拿到数据」—— 服务层会识别并报 `THROTTLED`，
绝不把它当成空结果。默认请求间隔已设为 8~12 秒；同一批采集复用同一个客户端
（只拉一次 robots.txt），批量抓取时请不要调低间隔。

**数据真实性**：榜单名次、ASIN、标题、评分、评论数、价格全部取自页面实际内容，
解析不到就留 `None`，**不会**填 0 或估算。自然流量词**不含搜索量/排名分/转化率** ——
页面不提供这些指标，编造出来会误导选品决策。
```

结果为 stdout JSON，INFO/WARNING/ERROR 日志在 stderr（含 ASIN、URL 和状态）。搜索页面或报价页面为空可能是 DOM 变化，不代表销量为零；`stored=false`。验证码、HTTP 错误、robots 无法获取或拒绝、重定向、网络/解析/数据库错误均不会自动重试。串联时一个详情或报价失败会记录并继续其他 ASIN；搜索失败则结束。robots 的 404/410 视为无规则，其他非 200 保守拒绝；不自动跟随重定向。User-Agent 为 Chrome，curl_cffi 使用 Chrome TLS 指纹；这不是许可，也不保证不会被拦。

## 沙箱 SQLite 预览（仅开发使用）

SQLite 只在 `AMZ_SQLITE_PREVIEW=1` 时允许，正式默认仍是 PostgreSQL。沙箱需执行：

```bash
cd backend/amazonCrawler
mkdir -p ../var/preview
export AMZ_SQLITE_PREVIEW=1
export AMZ_DATABASE_URL='sqlite:///../var/preview/amazon.sqlite3'
python main.py init-db
python main.py pdp --asin B09G9FPHY6
```

需要在数据中心页面显示时，后端进程单独配置 `AMZ_SQLITE_PREVIEW_PATH` 为该 SQLite 文件的绝对路径，并设置 `AMZ_SQLITE_PREVIEW_ORG_ID` 为允许查看的组织 ID，然后重启后端。未配置或非指定组织时接口不启用；指定组织用户仍须具备 `datahub:view`。只读 API 是 `GET /api/v1/datahub/crawl-preview/amazon`，最多返回 100 条；它不创建表、不写数据、不把数据作为正式商品资产。缺失文件时报错，不偷偷创建空库。

沙箱 SQLite 最初从本地 PostgreSQL 快照**单次复制**，此后两个数据库不会自动同步；页面或命令可独立更新 SQLite。缺失字段保持 NULL。新运行 CLI 时只有显式将 `AMZ_DATABASE_URL` 指向该 SQLite 文件才会更新预览；在 PostgreSQL 运行 CLI 不会自动刷新 SQLite。SQLite 不提供生产多租户、正式同步、备份和生产并发保障，请勿用于生产。关闭预览请移除后端两个环境变量并重启。

### 页面直接获取（仅沙箱）

沙箱管理员可在后端进程显式设置 `AMZ_SANDBOX_UI_RUN=1`，同时设置上述 SQLite 路径和组织 ID；默认关闭。

> **`.env` 里写这三个变量必须能生效。** 早期 pydantic-settings 只把「模型里声明过的
> 字段」从 `.env` 读进 `Settings`，不会把 `.env` 的其它键导出到 `os.environ`，
> 于是这些用 `os.getenv()` 直接读的变量「配了却不生效」。现在
> `app/core/config.py` 会调用 `load_dotenv(..., override=False)` 把 `.env` 同步进
> `os.environ`（真实环境变量优先级更高），配置后重启后端即可生效。

**不可用原因分三类，界面必须分开显示，不要笼统说成「无权限」：**

| 情况 | 判定 | HTTP | 含义 |
| --- | --- | --- | --- |
| 缺 `AMZ_*` 配置 | 部署配置问题 | **503** | 不是账号权限问题，提示缺哪些变量 |
| 组织不在白名单 | 授权问题 | **403** | 这才是真正的「无权使用」 |
| 配置齐全且组织匹配 | 已启用 | 200 | `enabled=true` / `run_enabled=true` |

`GET /api/v1/datahub/crawl-preview/amazon` 始终返回 `enabled`、`run_enabled`、
`reason`、`hint`、`missing_config`，供界面说明「为什么不可用」。
`enabled` 表示只读快照预览可用，`run_enabled` 表示允许在页面触发真实抓取
（由 `AMZ_SANDBOX_UI_RUN=1` 单独控制）。登录拥有 `datahub:crawl:manage` 权限的账号，在「数据中心 → 爬虫采集 → Amazon 本地调研方案」选择商品详情、关键词搜索或报价，输入参数并点击获取。详情成功后按 ASIN 和日期写入预览 SQLite；搜索和报价只在本次页面中显示，不写入快照。不创建正式采集任务，不同步到商品资产或选品。服务端使用固定 Amazon 域名及严格参数校验，文件锁保证同一个预览库串行运行；robots 禁止、验证码、风控、网络故障或超时会显示错误，不自动重试。页面功能仅用于本地沙箱技术调研，禁止部署到商用或线上对外服务。移除 `AMZ_SANDBOX_UI_RUN` 并重启即可关闭。

### 软限流（重要）

Amazon 请求过密时会返回 **HTTP 200**，但正文只有 2KB 左右的页面骨架 —— 不含任何
商品、榜单或相关搜索内容。这**不是**「页面上没有数据」，而是「根本没拿到数据」。

共享 HTTP 客户端（`amazonCrawler/http_client.py` 的 `looks_degraded`）统一判定：
正文过短（< 50,000 字符）或一个内容标记都找不到，就判为**软限流**，
返回 `ok=False` + 错误码 `THROTTLED`，并写日志。CLI、沙箱接口与采集策略服务
共用这一套判断，不会把限流说成「采集成功但没结果」，也不会自动重试。

验证码 / 风控响应（403、429、503 或页面含验证码特征）同样直接判为 `BLOCKED` 并停止。

### 价格原文与小数点还原

Amazon 偶尔会把 `a-offscreen` 写成 `"$58308"` —— **小数点丢了**（真正的
`a-price-decimal` 元素是空的），cents 藏在 `a-price-fraction` 里。榜单解析会用
**页面自己的** `a-price-whole` + `a-price-fraction` 还原成 `583.08`，既不会当成
`58308`，也不臆造数字；页面没给出这两段就留空。划线参考价（`a-text-price`）不作为
现价。榜单条目同时保留 `price_raw`（页面上未经加工的原文），便于逐条核对。

### 解析与调度契约

搜索只返回 `asin,title,main_image,current_price,rating,review_count,parse_method`；PDP 返回用户指定的详情字段，Offers 返回指定的报价字段。均优先 JSON-LD、缺失字段 XPath 补全，`parse_method=jsonld` 表示采用有效 JSON-LD（其他字段仍可能由 XPath 补全），否则为 `xpath`。缺失值为 null；折扣率是根据可观察原价与现价计算的 0–1 比例，不是百分数。图片只提供公开 URL，动态或不在返回 HTML 的字段可能取不到。不会根据美元符号推断具体币种，也不会把 Amazon 自营配送笼统当成 FBA。详情缺失标题不覆盖原有快照。

同步 LangGraph 调度按 search → 每个 ASIN 的 PDP → 可选 offers 串行运行：仅对已获得的 ASIN 操作，robots 不允许不请求，单页 403/503/验证码不重试，记录后跳过该页并继续下一个 ASIN；搜索被拦则结束。逐字段合并时 offers > pdp > search，null 不覆盖已知值，同 ASIN 同日 upsert。数据库 `source` 为本快照最高有效来源，`field_sources` 记录每个字段来源；历史旧表没有来源信息时将已有非空字段保守视为 PDP 来源，不猜测 offers。

旧数据库不会自动迁移：先备份，再运行 `python main.py migrate-db`，仅为 `amazon_product_snapshot` 增加 `source`、`snapshot_data`、`field_sources`；新库用 `init-db` 可直接创建。SQLite 沙箱已先备份再迁移，正式 PostgreSQL 未自动迁移。页面“自动串联”单次最多 20 个 ASIN（默认 10），仅采集所选搜索页；CLI 上限 20。该同步请求不是持久任务：页面断线不表示后台回滚，不支持断点恢复或后台状态查询；请求超时中止子进程，已提交的快照保留。沙箱 SQLite 不同步正式数据中心，正式导入须用户在页面选择许可数据集并确认。

### 导入国外数据集

页面选择采集结果后，可导入本组织已配置 Amazon 平台、COMPLIANT_CRAWL 数据源和真实许可说明的**正式**国外数据集。创建数据源时填写实际许可依据；创建数据集时关联该来源并选择正式数据，禁止把演示或未授权数据标成正式。导入需采集管理及数据集管理权限、数据集访问权限和用户确认；采集结果签名绑定用户与组织，30 分钟内有效。系统按数据集、ASIN 和快照日跳过重复，记录导入批次、采集时间、来源与血缘，保留原始价格符号并不推断币种。写入标准化记录，不自动创建或覆盖统一商品资产；国外数据池中选择数据集的“查看”可查看这些记录。原始 HTML 未保存。导入与采集的实际许可仍须由使用方确认，robots 规则不代表商业授权。

### 币种与价格元数据
默认解析函数保留原有严格字段契约；页面采集及串联调用启用价格元数据，保留同一报价中明确出现的 ISO 币种、带限定前缀的符号及原始价格。根据用户约定，仅 Amazon 美国站的单独 `$` 按 USD 处理，`currency_source=us_marketplace_dollar_rule` 表示推定，页面明确币种优先（`page_explicit`），不换汇。新价格替换快照时不会继承不同观察的币种；旧快照不自动补造币种。

### 月度购买提示观测表（按月销量走势）

`amazon_monthly_purchase_signal` 表以 `(asin, month)` 为主键，保存每个商品每个月的观测点：`lower_bound` 为页面提示给出的下限（`1K+ bought in past month` → 1000），`label` 为原始文案，`exact` 恒为 false。写入 `amazon_product_snapshot` 时同步 upsert 当月观测点；同月重复采集只更新该月的记录，不同月份累计成序列。**该值是公开页的下限信号，不是精确销量，也不是卖家后台订单数**；页面无购买提示时不写记录，界面显示空态而不补零。旧库可用 `python main.py migrate-db` 补建该表后回填，或用 `backend/scripts/backfill_monthly_sales.py` 从已有快照回填（`--dry-run` 预览）。

### 购买提示、配送与日期
启用页面价格元数据时，PDP 会额外保留公开页明确出现的近月购买提示原文（`purchase_badge_last_month`，可能是 1K+ 等区间提示，不等同精确月销量）、`date_first_available` 原文（商品页面首次可售日期，不保证是当前卖家的上架时间）及 Buy Box 配送证据 `fulfillment_text`。仅明确由 Amazon 配送标记 FBA，明确 seller/merchant 配送标记非 FBA；其他情况为未知。公开页没有可靠总销量时 `total_sales` 为 null，不从评论或排名推算。历史快照不会自动补齐。
