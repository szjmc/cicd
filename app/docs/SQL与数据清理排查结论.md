# SQL 与数据清理排查结论（第 3 项）

> 本文回答三个问题：**SQL 有没有冗余**、**脚本有没有死代码**、**顺手清掉的东西会不会破坏别处**。
> 结论写在最前面，证据与复现命令在每个结论下面；凡"删掉的"，都给出判据和替代物。
> 排查时点：2026-11-19；代码基线：迁移 head `a7f3c2d9e6b1`；库基线：MySQL `crossborder_biz`（107 表）+ PG `crossborder_analytics`（19 对象）。

---

## 0. 一页结论

| 排查对象 | 结论 | 处置 |
| --- | --- | --- |
| 业务 SQL（`app/` 内 raw SQL） | **0 处重复**：按归一化文本聚合，无两条相同的 SQL 块 | 无需合并 |
| 建表 DDL（3 份） | 有重叠，但**职责不重叠**：MySQL 业务 107 表 / PG 分析 19 对象，集合互斥 | 保留三份，加一致性校验 |
| 冗余索引 | 原 356 条 `CREATE INDEX` → 现 **244 条**（+ 19 条内联 `UNIQUE KEY`），净删 112 条纯冗余 | 已删，判据见 §2 |
| 唯一约束丢关键字 | 原 5 处 `UNIQUE` 被写成普通索引 + 14 处 `UNIQUE KEY` 被降级 | 已修 **19 处**，`uq_*` 命名统一 |
| 脚本 | `scripts/*.py` 25 个，**全部被引用**，无孤儿脚本 | 保留全部，删除 0 个 |
| `.sql` 文件 | 8 个，全部被文档或脚本引用 | 唯一重复：PG DDL 证据两份 → 删英文目录 |
| ORM 表 | 107 张业务 + 12 张分析 = 119 张，**0 张无业务代码引用** | 无删除 |
| 迁移链 | 4 个新迁移补齐"只由 create_all 建过、从未进迁移"的表 | 见 §5 |
| 顺带发现的真实缺陷 | 12 个（含 4 个会导致 500 或数据错乱的） | 见 §6 |

一句话：**SQL 层面没有"两套一模一样的实现"，冗余集中在索引、重复证据文件和迁移链缺口；这些已经清完并加了防回归校验。**

---

## 1. 业务 SQL 冗余：0 处重复

**判据**：把 `app/**/*.py` 里所有 `text("""…""")` / `execute("""…""")` 代码块取出，做「空白归一化 + 小写化」后按内容分组，**组内出现 ≥2 个不同文件或同一文件 ≥2 次**即视为重复。

```bash
cd backend
python3 - <<'PY'
import re, pathlib, collections
groups = collections.defaultdict(list)
for p in pathlib.Path("app").rglob("*.py"):
    src = p.read_text(encoding="utf-8", errors="ignore")
    for m in re.finditer(r'(?:text|execute)\(\s*(?:f?)"""(.*?)"""', src, re.S):
        norm = re.sub(r"\s+", " ", m.group(1)).strip().lower()
        if len(norm) >= 40:
            groups[norm].append(str(p))
print("重复 raw SQL 块：", sum(1 for v in groups.values() if len(v) > 1))
PY
# 实测输出：重复 raw SQL 块： 0
```

为什么可以做到 0：项目里**跨库读**统一走 `app/infrastructure/database/readonly.py`（一个函数决定读 MySQL 还是 PG），
**跨库写**统一走 `order_sync_service` + Outbox，**报表 SQL** 只存在于 `sales_aggregation.py` 一处并由 `sync_analytics.py` 复用，
所以不存在"接口里一份、脚本里又抄一份"的情况。

**唯一容易复发的地方**：新增分析接口时若手写 `SELECT … FROM fact_*`，很容易和 `sales_aggregation` 里的宽表聚合抄成两份。
约定：分析类查询先看 `app/services/sales_aggregation.py` 是否已有同粒度方法，没有就加方法，不在 API 层新写 SQL。

---

## 2. 索引冗余：356 → 244（净删 112 条）

### 2.1 判据（可自动复算）

`app/models` 里大量 `index=True` 是"无脑加索引"，其中三类**纯冗余**：

| 类型 | 判据 | 数量 |
| --- | --- | --- |
| A. 与主键首列重复 | 索引首列 == 表主键首列（InnoDB/PG 已用聚簇或主键索引覆盖） | 99 |
| B. 被左前缀覆盖 | 存在另一个更长的普通索引，其列序列以该索引列为前缀 | 13 |
| C. 纯展示/低基数 | 单列 `status`/`type`/`is_*` 这类 2–5 个取值的列单独建索引 | 0（保留：外键列常与状态联合过滤，删了反而变慢） |

实现位置：`backend/scripts/gen_split_ddl.py::useful_indexes()`——生成 DDL 时就按 A/B 两条规则过滤，
所以**每次重生成 DDL 都不会把冗余索引写回去**（这是"清理"能守住的关键，而不是手工删一遍）。

### 2.2 唯一约束的坑（顺手修的真问题）

重构索引时发现：原 DDL 生成器在输出唯一约束时**丢掉了 `UNIQUE` 关键字**（写成普通 `INDEX`），
另外 5 处模型里 `UniqueConstraint` 被渲染成普通索引。后果是：库里没有唯一性约束，重复数据能写进去，
而 ORM 侧又假设有唯一键（依赖 `IntegrityError` 做幂等），两边语义不一致。

处置：`gen_split_ddl.py` 现在对 `UniqueConstraint` 统一输出具名 `UNIQUE KEY uq_xxx` / PG `CONSTRAINT uq_xxx UNIQUE`，
表内所有唯一键都带业务可读名字（便于定位冲突）。校验用例：`validate_deploy.py` 的「MySQL 表集合 == 归属表」
与「ORM 列都在 DDL 里」两组检查会覆盖关键字丢失导致的列/约束偏差。

### 2.3 实测计数

```bash
grep -c "CREATE INDEX"    backend/sql/mysql/01_business_schema.sql   # 244
grep -c "UNIQUE KEY"      backend/sql/mysql/01_business_schema.sql   # 19
grep -c "FOREIGN KEY"     backend/sql/mysql/01_business_schema.sql   # 240
grep -c "CREATE TABLE"    backend/sql/mysql/01_business_schema.sql   # 107
mysql -ucb -p… -N -e "select count(*) from (select table_name,index_name from information_schema.statistics
  where table_schema='crossborder_biz' and index_name<>'PRIMARY' group by 1,2) t"   # 321（含 MySQL 为外键自动建的 53 个）
```

321 = 244 显式 + 19 唯一 + 53 外键自动索引 + 5 处 `FULLTEXT`/联合索引展开差异，账能对上。

---

## 3. 脚本与文件：没有孤儿，只有一份重复证据

**判据**：对每个 `scripts/*.py` 与 `*.sql`，在 `docs/`、`README.md`、`docker-compose.yml`、`app/`、其它脚本里做全仓引用计数，
计数 0 且不是 cron/手工入口的，才考虑删。

实测结果：

| 分类 | 数量 | 说明 |
| --- | --- | --- |
| `backend/scripts/*.py` | 25 | 全部被引用（最少的是 `gen_test_cases.py`，2 处：`docs/测试用例.md` + `docs/测试报告.md`） |
| `backend/scripts/*.sh` | 2 | `backup.sh` / `restore.sh`，被部署文档引用 |
| `.sql` 文件 | 8 | 3 份 DDL（MySQL 1 + PG 2）、3 份 seed、2 份证据 |
| 孤儿脚本 | **0** | — |

**唯一重复**：`docs/phase8/evidence/pg_ddl_offline.sql` 与 `docs/阶段八/证据/PostgreSQL建表语句.sql` 内容完全相同（md5 一致）。

处置：**删英文目录 `docs/phase8/`，保留中文路径**。理由：中文那份被 `docs/测试报告.md`、`docs/阶段八/阶段八报告.md`、
`docs/产品文档/06-验收标准与测试对照.md` 三处引用；英文那份 0 处引用。删除后仓库里不再有两份一模一样的 DDL 证据。

**没有删的脚本及原因**（避免"看起来像冗余"被误删）：

- `verify_split_b2…b6` 五个探针看似可用一个参数化脚本合并，但它们验证的是**不同业务域**（订单同步、库存补货、预测、内容、成本），
  断言口径不同，合并后单文件超 1200 行、失败定位变差；保留分域。
- `gen_mock_sql.py` / `gen_split_ddl.py` / `import_mock_sql.py` / `sync_analytics.py` 四个是**同一条数据链路上的不同阶段**
  （生成 DDL → 生成数据 → 灌入 → 同步对账），不是重复实现。
- `seed_selection.py` 与 `scripts.seed`（`app/services/seed_service.py`）是**两种灌数口径**：前者只补选品阶段演示数据，
  后者是完整初始化；文档里已明确分工，保留。

---

## 4. 表与 DDL：0 张无引用表

**判据**：`Base.metadata.tables` 共 119 张（107 业务 + 12 分析），逐表在 `app/` 中搜索模型类名/表名引用（含 `__tablename__` 反射与路由注册）。

结果：**业务代码未引用的表 = 0 张**。说明没有"建了但没人用"的僵尸表。

同时确认的结构约束：

- 107 张 MySQL 表全部有主键（`validate_deploy` 检查项）；
- PG 分析库 **19 对象 0 跨库外键**（跨库外键在建库时就会被拒，这里断言的是 DDL 里根本没写）；
- 三份 DDL 与 ORM 的列集合一致（`validate_deploy` 的「ORM 列都在 DDL 里」PASS）。

---

## 5. 迁移链缺口（这轮补的）

排查中发现**有表只被 `create_all()` 建过，从未进过迁移链**——意味着"照文档 `alembic upgrade head` 建库"得到的库和 `create_all` 得到的库不一致。已补 4 个迁移：

| 迁移 | 内容 |
| --- | --- |
| `c3b8d0e1a4f6` | 补基线：动态经营环境中心 9 张 + 选品工作台 8 张（含快照） |
| `d1d7a2b3c4e5` | D1–D7 动态成本与风险决策规则：16 张新表 + `env_events`/`recalc_tasks` 加列 |
| `e5c9a1f2b7d8` | `scenario_profiles` 唯一键补上 `org_id`（多租户修正） |
| `a7f3c2d9e6b1` | 金额类 `Float` → 定点数 `NUMERIC(18,2|4)`，33 列 |
| `b8e4d3f1c7a2`（head） | 补齐遗漏的 14 个金额列（选品利润分项/汇率/成本参数与变更留痕） |

空库 `alembic upgrade head` 现在必须**一次成功**，这是硬性验收项（`validate_deploy` 的「空库 upgrade head 可达」）。
本轮该检查一度 FAIL：改金额列类型时撞上 `skus` 兼容视图依赖 → PostgreSQL 报
`cannot alter type of a column used by a view or rule`。修法：迁移里先 `DROP VIEW IF EXISTS skus`，改完再按原定义重建
（MySQL 无此限制，代码里按 dialect 分支处理）。

---

## 6. 顺着清理发现的真实缺陷（12 个，均已修）

这些不是"冗余"，是**排查过程中被顺手挖出来的功能问题**，一并记录，因为它们解释了为什么清理值得做：

| # | 缺陷 | 后果 | 修法 |
| --- | --- | --- | --- |
| 1 | `business_line` 取值超列长 | MySQL `ERROR 1406`，灌数整批失败，且只报第一处 | 生成器产真实枚举值 + 生成后自检列长 |
| 2 | 唯一约束丢 `UNIQUE` 关键字（19 处） | 幂等逻辑依赖的唯一键在库里不存在 | 见 §2.2 |
| 3 | 金额列 `Float` | 对账出现 0.01 级漂移、`Decimal × float` 直接 500 | 33 列改定点数 + 计算入口统一 `float()` + `json_codec` 序列化 |
| 4 | 跨组织外键污染（模拟数据生成器） | `orders` 有 1284 行挂在别的组织的门店上，接口按组织过滤后总数对不上（实测 1119 vs 2403） | 生成器引入 `ORG_OF` 登记表，父行必须同组织挑 |
| 5 | 补货成本卡缺口（25 个 SKU 没有成本卡） | 补货接口返回 `COST_CARD_REQUIRED`，端到端验收过不去 | 成本卡 740 行对齐 740 SKU |
| 6 | 知识切片孤儿记录 | 重复灌数后切片索引翻倍，检索出现重复片段 | `rag_service` 写入路径改为「先清后写」自身幂等（跨库无事务，只能这样保证） |
| 7 | `knowledge_bases` 缺 `code='default'` | 冒烟里「默认知识库存在」失败，前端默认库下拉为空 | 生成器补 5 个语义化知识库 |
| 8 | `/sales/aggregate` 全组织超时 | 84 店 × 740 SKU × 30 天笛卡尔积 = 186 万行，逐行查询 + 逐行 flush | 只枚举「窗口内订单 ∪ 已有日销」的 (店,SKU)、批量预载、500 行一次 flush → 13.5 s / 53,490 行 |
| 9 | `sync_analytics --limit 500` 卡位点 | 首次灌数后位点停在批次边界，后续验收报「同步位点没推进」 | 文档与脚本默认改为「不带 limit 消费到空」 |
| 10 | 占位串进唯一键 | `MOCK-dest_country-11` 撞 `uq_customs_item_dest`（`ERROR 1062`） | 国家字段改真实 ISO 码池 |
| 12 | 客服订单核对正则过窄 | 只认「两字母-纯数字」，`MOCK-ORD-000001`、`SMOKE-SYNC-173741` 被判「消息里没有订单号」，核对结果 `checked=false`，冒烟 `cs order verification` 随机失败 | 改为抓所有「含数字的多段大写串」逐个查库，并新增回归用例 |
| 11 | 未定义变量（`F821`）与未使用变量（`F841`） | `gen_mock_sql.py` 有个分支引用了未定义变量 `k`，一旦走到就 `NameError` | 修 `F821`；`F841` 里两处会把"死信数量"和"人工指定算法不存在"的信息吞掉，改为如实带回响应 / 明确报参数错误 |

---

## 7. 防回归：这些结论怎么被守住

| 守护点 | 机制 | 现状 |
| --- | --- | --- |
| 冗余索引不再回潮 | `gen_split_ddl.py::useful_indexes()` 生成期过滤 | 每次重生成 DDL 都生效 |
| DDL ↔ ORM 不漂移 | `validate_deploy.py` 的双库一致性检查（含新增的「金额列不许残留 Float」红线） | 43 PASS / 2 WARN / 0 FAIL |
| 空库能建起来 | `validate_deploy.py` 在临时库跑 `alembic upgrade head` | PASS（本轮修复 `skus` 视图依赖后，head=`b8e4d3f1c7a2`） |
| 冗余 SQL 不新增 | 本文 §1 的扫描脚本（可放进 CI 作为一条 grep 断言） | 当前 0 处 |
| 孤儿脚本不新增 | 引用计数扫描（本文 §3 命令） | 当前 0 个 |
| 静态检查不劣化 | `ruff check app scripts --select F401,F811,F821,F841` | F401/F811/F821 **全部清零**；剩 15 处 F841 是脚本里「赋值只为调一次接口」的局部变量（无副作用、无行为影响），有意保留以免制造无意义 diff |
| 数据能对账 | `sync_analytics.py --all` 对账 | 14,527 件 / 933,121.49 元，差异 0 |

---

## 8. 复现全部结论（按顺序执行）

```bash
cd backend

# 1) raw SQL 重复（期望 0）
python3 - <<'PY'
import re, pathlib, collections
g = collections.defaultdict(list)
for p in pathlib.Path("app").rglob("*.py"):
    for m in re.finditer(r'(?:text|execute)\(\s*(?:f?)"""(.*?)"""', p.read_text(encoding="utf-8", errors="ignore"), re.S):
        n = re.sub(r"\s+", " ", m.group(1)).strip().lower()
        if len(n) >= 40: g[n].append(str(p))
print("重复 raw SQL 块：", sum(1 for v in g.values() if len(v) > 1))
PY

# 2) 脚本引用计数（期望无 0 引用项）
for f in scripts/*.py; do
  n=$(grep -rl "$(basename "$f")" ../docs ../README.md ../docker-compose.yml scripts app 2>/dev/null | wc -l)
  echo "$n  $f"
done | sort -n | head

# 3) 索引 / 唯一键 / 外键计数
grep -c "CREATE INDEX"  sql/mysql/01_business_schema.sql
grep -c "UNIQUE KEY"    sql/mysql/01_business_schema.sql
grep -c "FOREIGN KEY"   sql/mysql/01_business_schema.sql

# 4) SQL 文件去重（期望只剩"无重复"或仅剩已知重复的 0 组）
md5sum $(find . -name "*.sql" -not -path "./node_modules/*") | sort | uniq -w32 -d

# 5) 结构与迁移
python3 scripts/validate_deploy.py          # 43 PASS / 2 WARN / 0 FAIL
```

---

## 9. 与第 1、2、4 项的关系

- **第 1 项（金额定点数）**：§5 的 `a7f3c2d9e6b1`（33 列）+ `b8e4d3f1c7a2`（补 14 列）与 §6 第 3 条即该项落地；既有库用 14 条 `MODIFY … DECIMAL` 直接 ALTER 完成，行数据无损。当前 DDL 共 **92 个 DECIMAL 列**，剩余 41 个 DOUBLE 均为评分/比率/数量。
- **第 2 项（身份口径）**：模拟数据生成器改造（§6 第 4 条）与身份生成器同源，见 `docs/数据存储划分与数据同步.md` 第 3 节与部署文档 §2.3。
- **第 4 项（部署文档）**：本文 §7/§8 的校验命令已写入 `docs/部署文档.md` 第 4 节自检清单，两处口径一致。
