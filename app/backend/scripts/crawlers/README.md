# 采集脚本（scripts/crawlers）

合规优先的公开数据采集器。**不绕过任何反爬**：不换 IP、不模拟登录、不解验证码、不改 UA 伪装浏览器。
抓不到就如实记 `FETCH_FAILED` / `BLOCKED`，绝不把「没抓到」写成 0 或编造数据。

## 1. 目录

```
scripts/crawlers/
├── compliance.py      # robots.txt 闸门、限速、合规单次 GET、值状态语义、GTIN 校验
├── targets.py         # 目标注册表：一个站点 = 抓取策略 + 解析器 + 合规结论
├── runner.py          # 执行器：抓 → 解析 → JSONL →（可选）回传数据中心
└── parsers/
    ├── amazon.py      # Amazon 商品页/搜索页解析（多路兜底 + JSON-LD 优先）
    └── books.py       # books.toscrape.com（公开练习站点）
```

## 2. 能力与边界

| 目标 | 能不能实时抓 | 说明 |
|---|---|---|
| `books`（books.toscrape.com） | ✅ 可以 | robots.txt 404 → 按 RFC 9309 视为允许；站点自述供爬虫练习。**本仓库用它验证整条链路** |
| `amazon`（`/dp/<ASIN>`） | ⚠️ 通常被拦 | robots.txt 允许 `/dp/`（只禁止 e-mail-friend、product-availability 等子路径），但站点有强反爬：实测直接请求返回 **503**（本仓库如实记为 `FETCH_FAILED`，不当成数据） |

**关于「历史价格」**：商品页只给当前价，页面里没有历史曲线。要历史只有三条正路：

1. **自己积累**（本仓库默认做法）：每抓一次写一条 `dh_pg_price_history`（`value_state=OBSERVED`），
   按天跑就形成自己的历史序列；
2. **官方接口**：Amazon Product Advertising API（PA-API 5.0，需卖家/联盟账号与密钥）；
3. **第三方历史数据服务**：Keepa / camelcamelcamel 等（付费，注意其 ToS）。

脚本不会假装能从商品页里刮出历史价。

## 3. 用法

```bash
cd backend                    # 激活 .venv

# ① 只抓不落库（推荐先跑，看能拿到什么）
python -m scripts.crawlers.runner --target books --pages 1 --limit 5 --dry-run

# ② 准备演示目录与任务（幂等，会打印 task_id）
python -m scripts.seed_crawl_demo

# ③ 抓完回传：标准化 → 统一资产 → 质量 → 版本 → 价格历史
python -m scripts.crawlers.runner --target books --pages 2 --limit 10 \
    --post http://127.0.0.1:8002 --task-id <task_id>

# ④ Amazon：解析浏览器里另存的商品页（不联网，不触发反爬）
python -m scripts.crawlers.runner --target amazon --html-dir ./saved_html --dry-run

# ⑤ Amazon 实时抓（robots 允许的 /dp/ 路径；被拦会记 BLOCKED 并给出替代方案）
python -m scripts.crawlers.runner --target amazon --asins B08N5WRWNW --min-interval 5
```

常用参数：

| 参数 | 默认 | 说明 |
|---|---|---|
| `--min-interval` | 2.0 | 同域最小间隔（秒），带抖动；并发恒为 1 |
| `--limit` | 10 | 最多处理多少条/页 |
| `--asins` | 空 | 指定 ASIN 列表 |
| `--html-dir` | 空 | 离线解析目录（`*.htm/*.html`，文件名用 ASIN 最好） |
| `--dry-run` | 关 | 只写 JSONL，不回传 |
| `--out` | `var/crawl/<target>-<ts>.jsonl` | JSONL 输出路径 |

## 4. 回传的数据长什么样

每行一页，抓取状态与解析结果分开：

```json
{"url":"https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html",
 "http_status":200,"value_state":"OBSERVED",
 "parsed":{"title":"A Light in the Attic","price":51.77,"currency":"GBP",
           "category":"Poetry","availability":"In stock (22 available)","upc_raw":"a897fe39b1053632",
           "missing":["spec","external_id"]},
 "raw":{"html_sha256":"131be…","fetched_at":"2026-11-20T09:12:16+00:00"},
 "quality_flags":{"missing_fields":["spec","external_id"]},"note":""}
```

`value_state` 语义：

| 值 | 含义 | 下游行为 |
|---|---|---|
| `OBSERVED` | 抓到并解析出字段 | 生成标准记录 → 统一商品 → 价格历史 |
| `MISSING` | 抓到了但关键字段缺失 | 记异常区，不填 0 |
| `ZERO` | 页面确实标 0 价 | 保留 0 但打标记，与「没抓到」区分 |
| `FETCH_FAILED` | 超时/5xx/网络错误 | 只留痕，不建商品 |
| `BLOCKED` | robots 禁止 / 验证码 / 429 | 只留痕，不建商品；日志给出替代方案 |

后端接口：`POST /api/v1/datahub/crawl-tasks/{id}/ingest`
（要求该任务 `respect_robots=true` 且 `compliance_note` 非空，否则 403；单次最多 500 页）。

## 5. 想接新平台

1. 在 `parsers/` 写解析函数（输入 HTML，输出标准字段，拿不到就 `None` + 进 `missing`）；
2. 在 `targets.py` 注册：`base`、`list_urls`/`detail_urls`、解析器、`compliance`（robots 结论与推荐路径）；
3. 先在 `--dry-run` 下确认字段对得上，再回传；
4. 在 README 与本文件补一行合规结论 —— **没有合规结论的源不要接**。

## 6. 反例（不要这么做）

- 用无头浏览器伪装成真人绕验证码；
- 轮流换 UA / 代理池 / IP 池躲频控；
- 抓需要登录才能看的内容（除非是站点明确授权的账号，且任务 `login_state=AUTHORIZED_ACCOUNT`）；
- 把「抓失败」写成 0 或沿用上一次的价格 —— 这会污染价格历史与质量评分。
