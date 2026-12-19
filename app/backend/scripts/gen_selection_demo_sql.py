#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""选品域（M4）+ 动态经营环境（M8）演示数据：生成可直接执行的 MySQL SQL。

为什么单独有这一个脚本
----------------------
`gen_mock_sql.py` 是**通用**填充器：它按列名猜值，对枚举列一律给 `MOCK-{col}-{i}`。
用在订单/商品上还行，用在选品上就是灾难——实测产出过：

    selection_items.bucket = 'MOCK-bucket-1'      ← 不是 CANDIDATE/PENDING/EXCLUDED
    selection_runs.margin_threshold = 771.88      ← 利润率 77188%
    env_events.event_state = 'mock'               ← 不是 ACTUAL/FORECAST/PENDING_VERIFICATION

于是前端三分区按枚举过滤，永远筛出 0 条，页面看起来"没有数据"。
本脚本只负责这三类**语义强约束**的表，产出人可读、业务自洽的演示数据。

保证正确性的三道闸
------------------
1. 列定义**从 DDL 解析**（`sql/mysql/01_business_schema.sql`），不手抄列名；
   NOT NULL 且无默认值的列必须有值，否则直接报错退出，不生成半截 SQL。
2. 利润率用后端同一个纯函数 `app.agents.product_selection.pricing.compute_cost`
   **复算一遍**，与写入值不一致就报错——保证页面上的利润率点开能算得出来。
3. 三区归属按 `selection_service._refresh_state` 的真实规则构造：
   低毛利/类目禁用/风险 HIGH → EXCLUDED；有缺项或有 OPEN 问题或风险未定 → PENDING；否则 CANDIDATE。

用法
----
    cd backend
    python3 scripts/gen_selection_demo_sql.py                 # 默认写 seed/mysql-选品域-模拟数据.sql
    mysql ... crossborder_biz < seed/mysql-选品域-模拟数据.sql
    python3 scripts/gen_selection_demo_sql.py --check         # 只做自检，不写文件
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.agents.product_selection.pricing import CostInput, compute_cost  # noqa: E402

DDL_PATH = os.path.join(ROOT, "sql", "mysql", "01_business_schema.sql")
OUT_PATH = os.path.join(ROOT, "seed", "mysql-选品域-模拟数据.sql")

SEED = 20261119
rng = random.Random(SEED)
NOW = dt.datetime(2026, 11, 19, 2, 0, 0)
ORG_ID = 1
ADMIN_ID = 1

FX_USD_CNY = 7.1034          # 与 cost_parameters 里的 fx.usd_cny 一致
FX_EUR_CNY = 7.7210
FX_GBP_CNY = 9.0512
FX_JPY_CNY = 0.0471
FX_BY_CURRENCY = {"USD": FX_USD_CNY, "EUR": FX_EUR_CNY, "GBP": FX_GBP_CNY, "JPY": FX_JPY_CNY}
PLATFORM_FEE_RATE = 0.15


# ══════════════════════════════════════════════════════════════════
# 1. 解析 DDL：拿到每张表的真实列定义
# ══════════════════════════════════════════════════════════════════
def parse_ddl(path: str = DDL_PATH) -> dict[str, dict[str, dict]]:
    src = open(path, encoding="utf-8").read()
    tables: dict[str, dict[str, dict]] = {}
    for m in re.finditer(r"CREATE TABLE `(\w+)` \(\n(.*?)\n\) ENGINE", src, re.S):
        name, body = m.group(1), m.group(2)
        cols: dict[str, dict] = {}
        for line in body.split("\n"):
            line = line.strip().rstrip(",")
            cm = re.match(r"`(\w+)`\s+([A-Z_]+(?:\([\d,]+\))?(?: UNSIGNED)?)(.*)$", line)
            if not cm:
                continue
            col, ctype, rest = cm.group(1), cm.group(2), cm.group(3)
            cols[col] = {
                "type": ctype,
                "nullable": "NOT NULL" not in rest,
                "autoinc": "AUTO_INCREMENT" in rest,
                "has_default": "DEFAULT" in rest,
            }
        tables[name] = cols
    return tables


DDL = parse_ddl()


# ══════════════════════════════════════════════════════════════════
# 2. 商品池：48 个真实选品场景（三区 18 / 16 / 14）
# ══════════════════════════════════════════════════════════════════
# (标题, 品牌, 类目, 售价, 币种, 发货, ASIN前缀, 月销文本, 低, 高, 排名, 上架天数, 决策)
CANDIDATE_POOL = [
    ("硅胶折叠沥水篮 厨房水槽收纳双层", "Homelux", "厨房用品", 25.99, "USD", "FBM", "B0C1K7", "月销 500+", 500, 800, 4210, 46, "TRY"),
    ("宠物自动饮水机 2.5L 静音循环过滤", "PetJoy", "宠物用品", 32.99, "USD", "FBA", "B0C2M1", "月销 1K+", 1000, 1500, 1870, 62, "TRY"),
    ("露营折叠桌椅五件套 铝合金轻量", "TrailGo", "户外运动", 54.99, "USD", "FBM", "B0C3N5", "月销 300+", 300, 500, 6120, 38, "TRY"),
    ("浴室免打孔置物架 304 不锈钢三层", "Homelux", "家居收纳", 22.99, "USD", "FBM", "B0C4P2", "月销 800+", 800, 1200, 2980, 71, "TRY"),
    ("婴儿硅胶分格餐盘 吸盘防摔", "BabyCare", "母婴用品", 18.99, "USD", "FBA", "B0C5Q8", "月销 2K+", 2000, 2500, 940, 54, "TRY"),
    ("车载磁吸手机支架 出风口 360 度", "DriveMate", "汽车配件", 19.99, "USD", "FBM", "B0C6R3", "月销 1.5K+", 1500, 2000, 1230, 29, "TRY"),
    ("美妆化妆刷清洗垫 硅胶折叠", "GlowKit", "美妆工具", 24.99, "USD", "FBA", "B0C7S9", "月销 600+", 600, 900, 3450, 44, "TRY"),
    ("办公桌面线缆收纳盒 木质磁吸盖", "DeskPro", "办公文具", 28.99, "USD", "FBM", "B0C8T4", "月销 400+", 400, 600, 5210, 67, "TRY"),
    ("园艺修枝剪套装 不锈钢 SK5 三件", "GreenHand", "园艺工具", 26.99, "USD", "FBM", "B0C9U1", "月销 350+", 350, 500, 4890, 33, "TRY"),
    ("筋膜按摩枪 四档静音迷你", "FitPulse", "健身器材", 49.99, "USD", "FBA", "B0D1V6", "月销 900+", 900, 1300, 2050, 58, "TRY"),
    ("厨房抽屉分隔收纳盒 可伸缩 4 件", "Homelux", "厨房用品", 21.99, "USD", "FBM", "B0D2W2", "月销 1.2K+", 1200, 1600, 1560, 41, "TRY"),
    ("宠物毛发清理滚筒 可重复使用", "PetJoy", "宠物用品", 16.99, "USD", "FBA", "B0D3X7", "月销 1.8K+", 1800, 2200, 780, 26, "TRY"),
    ("折叠水桶 户外便携 10L 双提手", "TrailGo", "户外运动", 23.99, "USD", "FBM", "B0D4Y3", "月销 300+", 300, 450, 6740, 49, "TRY"),
    ("真空压缩收纳袋 免抽气 8 件套", "HomeSpace", "家居收纳", 27.99, "USD", "FBA", "B0D5Z8", "月销 700+", 700, 1000, 3120, 36, "HOLD"),
    ("儿童硅胶围兜 可折叠 易清洗", "BabyCare", "母婴用品", 21.99, "USD", "FBA", "B0D6A4", "月销 2.5K+", 2500, 3000, 620, 22, "TRY"),
    ("洗车泡沫喷壶 高压手动 2L", "DriveMate", "汽车配件", 24.99, "USD", "FBM", "B0D7B9", "月销 500+", 500, 700, 4070, 55, "TRY"),
    ("睫毛夹加热卷翘 便携充电", "GlowKit", "美妆工具", 20.99, "USD", "FBA", "B0D8C1", "月销 800+", 800, 1100, 2610, 31, "TRY"),
    ("理线夹 桌面固线器 硅胶 12 个装", "DeskPro", "办公文具", 12.99, "USD", "FBM", "B0D9D5", "月销 1K+", 1000, 1400, 1980, 27, "TRY"),
]

PENDING_POOL = [
    ("硅胶烘焙垫 可重复使用 不粘", "BakeWell", "厨房用品", 19.99, "USD", "FBM", "B0E1E1", "月销 400+", 400, 600, 5320, 40,
     ["last_leg"], "MISSING_FULFILLMENT"),
    ("猫咪自动喂食器 定时定量 WiFi", "PetJoy", "宠物用品", 45.99, "USD", "FBA", "B0E2F6", "月销 700+", 700, 950, 2880, 52,
     ["fulfillment_fee"], "COST_UNVERIFIED"),
    ("登山速干毛巾 超细纤维 便携", "TrailGo", "户外运动", 17.99, "USD", "FBM", "B0E3G2", "月销 600+", 600, 800, 3910, 35,
     ["platform_fee_rate"], "RULE_AMBIGUOUS"),
    ("衣柜分层收纳架 免安装可叠加", "HomeSpace", "家居收纳", 29.99, "USD", "FBM", "B0E4H7", "月销 350+", 350, 500, 6100, 63,
     ["ad_plan"], "AD_PLAN_UNKNOWN"),
    ("宝宝辅食研磨碗 手动便携", "BabyCare", "母婴用品", 21.99, "USD", "FBA", "B0E5J3", "月销 900+", 900, 1200, 2140, 47,
     ["storage_share"], "SPEC_MISMATCH"),
    ("车载吸尘器 无线大吸力 便携", "DriveMate", "汽车配件", 39.99, "USD", "FBA", "B0E6K8", "月销 1.1K+", 1100, 1500, 1720, 39,
     ["fx_rate"], "RATE_MISSING"),
    ("化妆棉收纳盒 亚克力透明带盖", "GlowKit", "美妆工具", 13.99, "USD", "FBM", "B0E7L4", "月销 500+", 500, 700, 4460, 44,
     [], "VARIANT_OWNERSHIP"),
    ("文件收纳架 桌面多层 A4", "DeskPro", "办公文具", 25.99, "USD", "FBM", "B0E8M9", "月销 300+", 300, 450, 6880, 58,
     [], "IP_UNKNOWN"),
    ("花园浇花喷头 可调雾状金属", "GreenHand", "园艺工具", 18.99, "USD", "FBM", "B0E9N5", "月销 420+", 420, 600, 5050, 42,
     ["first_leg"], "BULKY_UNCLEAR"),
    ("瑜伽阻力带 五档套装 乳胶", "FitPulse", "健身器材", 22.99, "USD", "FBA", "B0F1P1", "月销 1.3K+", 1300, 1700, 1450, 30,
     ["unit_cost"], "COST_UNVERIFIED"),
    ("厨房砧板架 不锈钢可拆洗", "Homelux", "厨房用品", 24.99, "USD", "FBM", "B0F2Q6", "月销 380+", 380, 520, 5730, 51,
     [], "PLATFORM_FEE_UNKNOWN"),
    ("宠物猫抓板 瓦楞纸可替换芯", "PetJoy", "宠物用品", 20.99, "USD", "FBA", "B0F3R2", "月销 950+", 950, 1300, 2010, 34,
     ["last_leg", "ad_plan"], "MISSING_PRICE"),
    ("便携折叠椅 户外露营承重 150kg", "TrailGo", "户外运动", 36.99, "USD", "FBM", "B0F4S7", "月销 280+", 280, 420, 7130, 66,
     [], "MISSING_LISTING_DATE"),
    ("抽屉式收纳箱 加厚可叠放", "HomeSpace", "家居收纳", 33.99, "USD", "FBM", "B0F5T3", "月销 320+", 320, 460, 6420, 57,
     ["fulfillment_fee", "storage_share"], "COST_UNVERIFIED"),
    ("儿童防走失背包 防丢牵引绳", "BabyCare", "母婴用品", 19.99, "USD", "FBA", "B0F6U8", "月销 760+", 760, 1050, 2690, 45,
     [], "SPEC_MISMATCH"),
    ("车用遮阳挡 前挡风折叠防晒", "DriveMate", "汽车配件", 17.99, "USD", "FBM", "B0F7V4", "月销 680+", 680, 900, 3560, 37,
     ["platform_fee_rate"], "RULE_AMBIGUOUS"),
]

EXCLUDED_POOL = [
    # (标题, 品牌, 类目, 售价, 币种, 发货, ASIN, 月销, 低, 高, 排名, 上架天数, exclude_code, 原因)
    ("女士针织开衫 秋季宽松显瘦", "StyleCo", "服装", 34.99, "USD", "FBM", "B0G1W1", "月销 2K+", 2000, 2600, 830, 25,
     "APPAREL", "服装类目：尺码/退换/季节性风险高，不在本组织选品范围"),
    ("男士双肩包 商务通勤 15.6 寸", "BagLab", "箱包", 45.99, "USD", "FBA", "B0G2X6", "月销 1.4K+", 1400, 1800, 1180, 33,
     "BAG", "箱包类目：侵权与款式跟卖风险高，规则直接排除"),
    ("足球训练队服 定制印号", "KitPro", "球衣", 29.99, "USD", "FBM", "B0G3Y2", "月销 600+", 600, 850, 4120, 48,
     "JERSEY", "球衣类目：赛事授权与印花版权风险，规则直接排除"),
    ("北欧实木餐桌 1.4 米可伸缩", "WoodHome", "家具", 289.99, "USD", "FBA", "B0G4Z7", "月销 90+", 90, 140, 9800, 61,
     "FURNITURE", "家具类目：体积重量与售后成本不可控"),
    ("折叠沙发床 单人位 布艺", "WoodHome", "家具", 199.99, "USD", "FBA", "B0G5A3", "月销 120+", 120, 180, 8600, 55,
     "BULKY", "大件：头程按体积计费，测算后毛利不成立"),
    ("厨房刀具套装 主厨刀五件", "SharpEdge", "厨房用品", 39.99, "USD", "FBM", "B0G6B8", "月销 1.6K+", 1600, 2000, 1140, 29,
     "BRAND_RISK", "使用与知名厨具品牌近似的刀柄造型与配色"),
    ("儿童滑板车 三轮可折叠", "KidRide", "母婴用品", 59.99, "USD", "FBA", "B0G7C4", "月销 400+", 400, 600, 5400, 44,
     "PROHIBITED_SUSPECT", "儿童乘骑类需 CPC 认证与责任险，暂不做"),
    ("电子烟配件收纳盒", "VapeBox", "其他", 12.99, "USD", "FBM", "B0G8D9", "月销 300+", 300, 450, 7600, 38,
     "PROHIBITED_SUSPECT", "平台禁售类目关联品，规则直接排除"),
    ("硅胶保鲜盖 三件套 可拉伸", "BakeWell", "厨房用品", 9.99, "USD", "FBM", "B0G9E5", "月销 1.2K+", 1200, 1500, 1620, 26,
     "LOW_MARGIN", "AUTO"),
    ("一次性洗脸巾 100 抽", "GlowKit", "美妆工具", 8.99, "USD", "FBA", "B0H1F1", "月销 3K+", 3000, 3600, 480, 19,
     "LOW_MARGIN", "AUTO"),
    ("塑料衣架 50 个装 加厚", "HomeSpace", "家居收纳", 14.99, "USD", "FBM", "B0H2G6", "月销 1.8K+", 1800, 2200, 1020, 31,
     "LOW_MARGIN", "AUTO"),
    ("手机壳 液态硅胶 多机型", "CaseOne", "手机配件", 11.99, "USD", "FBA", "B0H3H2", "月销 4K+", 4000, 5000, 320, 21,
     "LOW_MARGIN", "AUTO"),
    ("毛巾浴巾三件套 纯棉", "SoftLine", "家纺", 27.99, "USD", "FBM", "B0H4J7", "月销 900+", 900, 1200, 2280, 36,
     "LOW_MARGIN", "AUTO"),
    ("数据处理服务 月度订阅卡", "DataNova", "服务", 49.99, "USD", "FBM", "B0H5K3", "月销 120+", 120, 200, 9100, 24,
     "MANUAL", "人工放弃：供应方为服务类，无法按实物核算头程与售后"),
]

# 12 类待确认问题（与 selection_service.QUESTION_CODES 一一对应）
QUESTIONS = {
    "MISSING_LISTING_DATE": ("上架时间缺失", "补充上架时间或提供可核实的上架依据"),
    "MISSING_PRICE": ("当前售价缺失", "补充抓取到的售价与币种"),
    "MISSING_FULFILLMENT": ("发货模式缺失", "确认 FBA / FBM"),
    "VARIANT_OWNERSHIP": ("公开购买量归属不确定（可能是父体总量）", "确认该购买量是否属于当前 ASIN"),
    "SPEC_MISMATCH": ("1688 货源规格/套装件数与目标商品不一致", "补充同款同规格货源链接与对照图"),
    "COST_UNVERIFIED": ("拿货价为未核实报价", "以详情页实际单件成交价重新核价"),
    "RULE_AMBIGUOUS": ("平台费用档位或类目归属存在歧义", "确认类目与适用费用规则版本"),
    "AD_PLAN_UNKNOWN": ("广告投放计划未定", "明确投放或不投放"),
    "BULKY_UNCLEAR": ("尺寸/重量看不准（大件与否不确定）", "补充包装尺寸重量与物流报价"),
    "RATE_MISSING": ("汇率缺失", "补充汇率来源与取值时间"),
    "IP_UNKNOWN": ("商标/专利检索结果需人工判断", "人工复核检索记录与附图，给出是否继续的结论"),
    "PLATFORM_FEE_UNKNOWN": ("平台抽点规则未确认", "确认类目与抽点比例"),
}


def asin(prefix: str, n: int) -> str:
    return f"{prefix}{n:04d}XK"


def ts(day_offset: float = 0.0, base: dt.datetime | None = None) -> dt.datetime:
    return (base or NOW) - dt.timedelta(days=day_offset)


# ══════════════════════════════════════════════════════════════════
# 3. 构造选品域数据
# ══════════════════════════════════════════════════════════════════
def build_selection() -> dict[str, list[dict]]:
    T: dict[str, list[dict]] = {k: [] for k in (
        "selection_runs", "selection_items", "selection_snapshots", "selection_offers",
        "selection_cost_models", "selection_risk_checks", "selection_questions",
        "selection_decisions")}

    runs = [
        dict(name="2026-11 北美+欧洲 家居与厨房选品（第 12 周）", market="US/DE/UK",
             category="厨房用品/家居收纳",
             criteria={"market": ["US", "DE", "UK"], "category": "ALL", "listing_within_months": 3,
                       "price_min": 15, "price_max": 60, "margin_threshold": 0.30,
                       "fulfillment": ["FBM", "FBA"], "monthly_bought_min": 300,
                       "sort_by": "bought_desc", "crawl_interval_hours": 24},
             margin_threshold=0.30, status="COMPLETED",
             funnel={"scanned": 1284, "filtered": 412, "ai_screened": 168, "sourced": 96,
                     "profit_ok": 41, "risk_cleared": 33, "reviewed": 22, "decided": 12},
             total_scanned=1284, collected_at=dt.datetime(2026, 11, 18, 2, 0),
             finished_at=dt.datetime(2026, 11, 18, 5, 40), data_source="TEST",
             contains_test_data=True, notes="演示任务：覆盖三区与 12 类待确认场景；成本为测试值。"),
        dict(name="2026-10 US 宠物与户外选品（第 8 周）", market="US", category="宠物用品/户外运动",
             criteria={"market": "US", "category": "ALL", "listing_within_months": 3,
                       "price_min": 20, "price_max": 80, "margin_threshold": 0.28,
                       "fulfillment": ["FBM"], "monthly_bought_min": 200,
                       "sort_by": "margin_desc", "crawl_interval_hours": 24},
             margin_threshold=0.28, status="COMPLETED",
             funnel={"scanned": 986, "filtered": 318, "ai_screened": 121, "sourced": 64,
                     "profit_ok": 28, "risk_cleared": 21, "reviewed": 15, "decided": 9},
             total_scanned=986, collected_at=dt.datetime(2026, 10, 21, 2, 0),
             finished_at=dt.datetime(2026, 10, 21, 4, 15), data_source="TEST",
             contains_test_data=True, notes="历史任务：保留用于对比漏斗变化。"),
        dict(name="2026-11 EU 站点扩张扫描（第 12 周）", market="DE", category="全类目",
             criteria={"market": "DE", "category": "ALL", "listing_within_months": 6,
                       "price_min": 15, "price_max": 70, "margin_threshold": 0.32,
                       "fulfillment": ["FBA"], "monthly_bought_min": 150,
                       "sort_by": "trend_desc", "crawl_interval_hours": 48},
             margin_threshold=0.32, status="RUNNING",
             funnel={"scanned": 402, "filtered": 143, "ai_screened": 58, "sourced": 12,
                     "profit_ok": 0, "risk_cleared": 0, "reviewed": 0, "decided": 0},
             total_scanned=402, collected_at=dt.datetime(2026, 11, 19, 0, 30),
             finished_at=None, data_source="TEST", contains_test_data=True,
             notes="运行中任务：用于验证「未完成任务的漏斗不应显示为 0 而应显示进度」。"),
    ]
    for i, r in enumerate(runs, start=1):
        r["id"] = i
        T["selection_runs"].append(r)

    item_id = 0
    snapshot_rows, offer_rows, cost_rows, risk_rows, q_rows, dec_rows = [], [], [], [], [], []

    def add_item(spec: dict) -> int:
        nonlocal item_id
        item_id += 1
        spec["id"] = item_id
        # 站点分布：70% US / 20% DE / 10% UK（同一任务的合并扫描，价格统一折算 USD 便于横向比较）
        rest = item_id % 10
        market = "US" if rest < 7 else ("DE" if rest < 9 else "UK")
        spec["market"] = market
        if spec.get("url"):
            host = {"US": "www.amazon.com", "DE": "www.amazon.de", "UK": "www.amazon.co.uk"}[market]
            spec["url"] = spec["url"].replace("www.amazon.com", host)
        T["selection_items"].append(spec)
        return item_id

    # ---- 候选区 18 个 ----
    for n, (title, brand, cat, price, cur, ful, pfx, btxt, blow, bhigh, rank, days, decision) in \
            enumerate(CANDIDATE_POOL, start=1):
        iid = add_item(dict(
            run_id=1, market="US", asin=asin(pfx, n), parent_asin=None, variant_role="STANDALONE",
            variant_confirmed=True, url=f"https://www.amazon.com/dp/{asin(pfx, n)}",
            title=title, main_image_url=None, brand=brand, category=cat,
            listing_date=(NOW - dt.timedelta(days=days)).date(), price=price, currency=cur,
            fulfillment=ful, monthly_bought_text=btxt, monthly_bought_low=blow,
            monthly_bought_high=bhigh, rank=rank, rank_category=f"{cat} 类目排名",
            source="CRAWL", collected_at=ts(1 + n % 6, dt.datetime(2026, 11, 18, 3, 20)),
            stage="DECIDED" if decision == "TRY" else "REVIEW", bucket="CANDIDATE",
            ai_advice="KEEP", ai_reason=f"需求稳定、竞争度可接受（{btxt}），1688 有同款同规格货源",
            exclude_code=None, exclude_reason=None, uncertainty_reason=None,
            last_decision=decision, last_decision_at=ts(2 + n % 4) if decision else None,
            data_source="TEST", contains_test_data=True,
            test_fields=["unit_cost", "first_leg", "last_leg", "fulfillment_fee", "storage_share"]))
        target_margin = 0.32 + (n % 5) * 0.024
        add_cost_stack(iid, price, cur, ful, target_margin, [], ts(2), cost_rows)
        add_offers(iid, cat, price, cur, n, offer_rows)
        add_risk(iid, "CLEAR" if n % 3 else "NONE", n, risk_rows, ts(3))
        add_snapshots(iid, price, cur, rank, blow, bhigh, ful, n, snapshot_rows)
        if decision == "TRY":
            dec_rows.append(dict(
                item_id=iid, decision="TRY", reason="毛利达标且商标检索清晰，先小批量 200 件试款",
                operator_id=ADMIN_ID, operator_name="张伟（选品负责人）", decided_at=ts(2 + n % 3),
                context={"margin": round(target_margin, 4), "mode": ful, "open_questions": 0,
                         "risk_conclusion": "CLEAR", "threshold": 0.30}))

    # ---- 待确认区 16 个 ----
    for n, spec in enumerate(PENDING_POOL, start=1):
        (title, brand, cat, price, cur, ful, pfx, btxt, blow, bhigh, rank, days,
         missing, qcode) = spec
        iid = add_item(dict(
            run_id=1, market="US", asin=asin(pfx, n + 100), parent_asin=None,
            variant_role="CHILD" if qcode == "VARIANT_OWNERSHIP" else "STANDALONE",
            variant_confirmed=qcode != "VARIANT_OWNERSHIP",
            url=f"https://www.amazon.com/dp/{asin(pfx, n + 100)}",
            title=title, main_image_url=None, brand=brand, category=cat,
            listing_date=None if qcode == "MISSING_LISTING_DATE" else (NOW - dt.timedelta(days=days)).date(),
            price=None if qcode == "MISSING_PRICE" else price, currency=cur,
            fulfillment=None if qcode == "MISSING_FULFILLMENT" else ful,
            monthly_bought_text=btxt, monthly_bought_low=blow, monthly_bought_high=bhigh,
            rank=rank, rank_category=f"{cat} 类目排名", source="CRAWL",
            collected_at=ts(1 + n % 5, dt.datetime(2026, 11, 18, 4, 10)),
            stage="PROFIT" if missing else "REVIEW", bucket="PENDING",
            ai_advice="UNSURE", ai_reason="需求与竞争度均可，但关键输入不完整，先不下结论",
            exclude_code=None, exclude_reason=None,
            uncertainty_reason=QUESTIONS[qcode][0] + "：待补充后从对应环节继续",
            last_decision=None, last_decision_at=None,
            data_source="TEST", contains_test_data=True,
            test_fields=["unit_cost", "first_leg", "last_leg"]))
        add_cost_stack(iid, price, cur, ful, 0.34, missing, ts(1 + n % 4), cost_rows)
        add_offers(iid, cat, price, cur, n + 40, offer_rows)
        risk_concl = "UNKNOWN" if qcode in ("IP_UNKNOWN", "SPEC_MISMATCH") else "CLEAR"
        add_risk(iid, risk_concl, n, risk_rows, ts(2))
        add_snapshots(iid, price, cur, rank, blow, bhigh, ful, n, snapshot_rows)
        status = "OPEN"
        q_rows.append(dict(
            item_id=iid, stage="RISK" if qcode in ("IP_UNKNOWN",) else ("SOURCING" if qcode in
            ("SPEC_MISMATCH", "COST_UNVERIFIED") else "PROFIT"), code=qcode,
            question=QUESTIONS[qcode][0], required_info=QUESTIONS[qcode][1], status=status,
            answer=None, resolved_by=None, resolved_at=None))
        # 每 4 个里有一个"已答复但仍待复核"，演示答完不会自动放行
        if n % 4 == 0:
            q_rows.append(dict(
                item_id=iid, stage="SOURCING", code="COST_UNVERIFIED",
                question=QUESTIONS["COST_UNVERIFIED"][0], required_info=QUESTIONS["COST_UNVERIFIED"][1],
                status="RESOLVED", answer="已按详情页单件成交价 6.80 CNY 重新核价，截图见证据附件",
                resolved_by=ADMIN_ID, resolved_at=ts(1)))

    # ---- 已排除区 14 个 ----
    for n, (title, brand, cat, price, cur, ful, pfx, btxt, blow, bhigh, rank, days, code, reason) \
            in enumerate(EXCLUDED_POOL, start=1):
        iid = add_item(dict(
            run_id=1, market="US", asin=asin(pfx, n + 200), parent_asin=None, variant_role="STANDALONE",
            variant_confirmed=True, url=f"https://www.amazon.com/dp/{asin(pfx, n + 200)}",
            title=title, main_image_url=None, brand=brand, category=cat,
            listing_date=(NOW - dt.timedelta(days=days)).date(), price=price, currency=cur,
            fulfillment=ful, monthly_bought_text=btxt, monthly_bought_low=blow,
            monthly_bought_high=bhigh, rank=rank, rank_category=f"{cat} 类目排名",
            source="CRAWL", collected_at=ts(1 + n % 7, dt.datetime(2026, 11, 18, 5, 0)),
            stage="DECIDED", bucket="EXCLUDED",
            ai_advice="DROP",
            ai_reason={"LOW_MARGIN": "测算后毛利不达标", "MANUAL": "人工判断不做",
                       "PROHIBITED_SUSPECT": "疑似禁售/受限类目"}.get(code, f"类目规则直接排除（{code}）"),
            exclude_code=code, exclude_reason=(None if reason == "AUTO" else reason),
            uncertainty_reason=None,
            last_decision="ABANDON" if code in ("MANUAL",) else None,
            last_decision_at=ts(3) if code == "MANUAL" else None,
            data_source="TEST", contains_test_data=True,
            test_fields=["unit_cost", "first_leg"]))
        # 排除原因决定「停在哪个阶段」：
        #   类目规则 → FILTERED（参数筛选就拦下，不核价不测算）
        #   品牌/合规 → AI_SCREENED（AI 初筛判风险）
        #   低毛利 / 人工 → DECIDED（走完测算才被排除）
        if code in ("APPAREL", "BAG", "JERSEY", "FURNITURE", "BULKY", "PROHIBITED_SUSPECT"):
            # 参数筛选阶段就被类目规则拦下：没有核价、没有测算、没有 IP 检索
            T["selection_items"][-1]["stage"] = "FILTERED"
        elif code == "BRAND_RISK":
            T["selection_items"][-1]["stage"] = "AI_SCREENED"
            add_risk(iid, "HIGH", n, risk_rows, ts(2))
        elif code == "LOW_MARGIN":
            add_cost_stack(iid, price, cur, ful, 0.18 + (n % 4) * 0.02, [], ts(3), cost_rows)
            _c = cost_rows[-1]
            T["selection_items"][-1]["exclude_reason"] = (
                f"测算净利率 {_c['margin']:.2%} < 门槛 {_c['threshold']:.0%}，"
                f"{_c['mode']} 口径下不成立（总成本 {_c['total_cost']:.2f} {cur}）")
            add_offers(iid, cat, price, cur, n + 80, offer_rows)
            add_risk(iid, "CLEAR", n, risk_rows, ts(2))
        elif code == "MANUAL":
            # 人工放弃：走完了测算与检索，人判断不做
            add_cost_stack(iid, price, cur, ful, 0.30, [], ts(3), cost_rows)
            add_offers(iid, cat, price, cur, n + 80, offer_rows)
            add_risk(iid, "CLEAR", n, risk_rows, ts(2))
        add_snapshots(iid, price, cur, rank, blow, bhigh, ful, n, snapshot_rows)
        if code == "MANUAL":
            dec_rows.append(dict(
                item_id=iid, decision="ABANDON", reason="供应方为服务类，无法按实物核算头程与售后",
                operator_id=ADMIN_ID, operator_name="张伟（选品负责人）", decided_at=ts(3),
                context={"margin": None, "mode": ful, "open_questions": 0, "risk_conclusion": "NONE",
                         "threshold": 0.30}))

    # 一条「恢复复查」留痕：演示 RESTORE 会强制重新复核
    dec_rows.append(dict(
        item_id=item_id - 3, decision="RESTORE", reason="供应商换了同款模具，重新看一次",
        operator_id=ADMIN_ID, operator_name="李娜（运营）", decided_at=ts(1),
        context={"before": "EXCLUDED", "after": "PENDING", "new_question": "IP_UNKNOWN",
                 "margin": None, "mode": "FBM", "threshold": 0.30}))

    T["selection_snapshots"] = snapshot_rows
    T["selection_offers"] = offer_rows
    T["selection_cost_models"] = cost_rows
    T["selection_risk_checks"] = risk_rows
    T["selection_questions"] = q_rows
    T["selection_decisions"] = dec_rows
    return T


def add_cost_stack(item_id: int, price: float, cur: str, ful: str, target_margin: float,
                   missing: list[str], when: dt.datetime, sink: list[dict], skip: bool = False) -> None:
    """按目标利润率反推拿货价/头程，再用后端 compute_cost 复算（结果必须一致）。"""
    fx = FX_BY_CURRENCY[cur]
    fee_rate = PLATFORM_FEE_RATE
    ad_plan = "UNKNOWN" if "ad_plan" in missing else ("NONE" if item_id % 3 == 0 else "RESERVE_10PCT")
    mode = ful if ful in ("FBM", "FBA") else "FBM"

    price_total = price * (1 - target_margin)                       # 允许的总成本（售价币种）
    platform_fee = price * fee_rate
    ad = 0.0 if ad_plan == "NONE" else price * 0.10
    if mode == "FBA":
        fulfill = round(4.2 + price * 0.03, 2)                      # 已是售价币种
        remain = price_total - platform_fee - ad - fulfill
    else:
        fulfill = None
        remain = price_total - platform_fee - ad
    # remain（售价币種）换算成 CNY，再按 62% 拿货 / 17% 头程 / 21% 尾程（或仓储）拆分
    cny_total = max(remain, 5.0) * fx
    unit_cost = round(cny_total * 0.62, 2)
    first_leg = round(cny_total * 0.17, 2)
    last_leg = round(cny_total * 0.21, 2) if mode == "FBM" else None
    storage = round(cny_total * 0.06, 2) if mode == "FBA" else None

    vals = dict(unit_cost=unit_cost, first_leg=first_leg, last_leg=last_leg,
                fulfillment_fee=fulfill, storage_share=storage, platform_fee_rate=fee_rate,
                fx_rate=fx)
    for m in missing:
        if m in vals:
            vals[m] = None

    def _run(v: dict) -> dict:
        return compute_cost(CostInput(
            mode=mode, selling_price=price, price_currency=cur, cost_currency="CNY",
            fx_rate=v["fx_rate"], unit_cost=v["unit_cost"], first_leg=v["first_leg"],
            last_leg=v["last_leg"], fulfillment_fee=v["fulfillment_fee"],
            storage_share=v["storage_share"], ad_plan=ad_plan, ad_reserve=None,
            platform_fee_rate=v["platform_fee_rate"], threshold=0.30))

    out = _run(vals)
    # 反推 + 四舍五入后可能刚好差一点，逐步压缩拿货价直到达标（最多 6 次）
    for _ in range(6):
        if out["margin"] is None or out["margin"] >= target_margin:
            break
        if vals["unit_cost"] is None:
            break
        vals["unit_cost"] = round(vals["unit_cost"] * 0.97, 2)
        out = _run(vals)

    sink.append(dict(
        item_id=item_id, mode=mode, selling_price=price, price_currency=cur,
        fx_rate=vals["fx_rate"], fx_source="exchangerate.host（演示：测试值）" if vals["fx_rate"] else None,
        fx_at=when if vals["fx_rate"] else None,
        unit_cost=vals["unit_cost"], first_leg=vals["first_leg"], last_leg=vals["last_leg"],
        fulfillment_fee=vals["fulfillment_fee"], storage_share=vals["storage_share"],
        ad_reserve=ad if ad_plan != "UNKNOWN" else None,
        platform_fee_rate=vals["platform_fee_rate"],
        total_cost=out["total_cost"], margin=out["margin"], threshold=0.30,
        passes_threshold=None if out["passes_threshold"] is None else int(out["passes_threshold"]),
        missing_inputs=out["missing_inputs"] or None,
        rules={"version": "2026-11-01", "platform_fee_rate": fee_rate,
               "ad_reserve_rate": 0.10, "transit_days": {"FBM": 30, "FBA": 90}[mode],
               "source": "演示规则快照"},
        transit_days_max={"FBM": 30, "FBA": 90}[mode],
        contains_test_data=True,
        test_fields=["unit_cost", "first_leg", "last_leg", "fulfillment_fee", "storage_share"],
        computed_at=when, operator_id=ADMIN_ID,
        note=("缺项测算：只登记已知部分，不给利润率" if out["missing_inputs"]
              else f"按 {mode} 口径测算，净利率 {out['margin']:.2%}")))
    _ = skip


def add_offers(item_id: int, cat: str, price: float, cur: str, n: int, sink: list[dict]) -> None:
    suppliers = [
        ("义乌市恒泰日用品厂", "https://detail.1688.com/offer/6{n}1.html", 6.80),
        ("深圳市优创家居用品有限公司", "https://detail.1688.com/offer/7{n}2.html", 7.45),
        ("宁波市海曙区诚品工贸", "https://detail.1688.com/offer/8{n}3.html", 7.10),
    ]
    count = 2 if n % 3 else 3
    for k in range(count):
        name, url, base_price = suppliers[k]
        unit = round(base_price * (1 + (n % 5) * 0.06) + k * 0.35, 2)
        spec_matched = k != 1 or n % 4 != 0
        sink.append(dict(
            item_id=item_id, supplier_name=name, url=url.format(n=n * 10 + k),
            spec=("同款同规格，单件独立包装" if spec_matched else "仅配件（不含主体），规格不一致"),
            set_pieces=1, unit_price=unit, currency="CNY",
            price_condition="一件代发，含税不含运费" if k == 0 else "批量 500 件起，含税含运费",
            spec_matched=int(spec_matched), is_comparable=int(spec_matched),
            is_selected=int(k == 0), evidence={"image_match": spec_matched, "note": "图对照与尺寸表见附件"},
            quoted_at=ts(3 + k, dt.datetime(2026, 11, 17, 9, 30)), operator_id=ADMIN_ID,
            note=None))


def add_risk(item_id: int, conclusion: str, n: int, sink: list[dict], when: dt.datetime) -> None:
    level = {"HIGH": "HIGH", "CLEAR": "NONE", "UNKNOWN": "UNKNOWN", "NONE": "NONE"}[conclusion]
    sink.append(dict(
        item_id=item_id, check_type="TRADEMARK",
        query_terms=["折叠沥水篮", "silicone dish rack", "collapsible draining basket"],
        source="USPTO TESS（演示检索记录）",
        searched_at=when,
        matches=([{"title": "Collapsible Dish Rack", "serial": "97/123456", "owner": "Example LLC",
                   "url": "https://tsdr.uspto.gov/#caseNumber=97123456"}] if conclusion == "HIGH" else []),
        images=None,
        similarity_note=("外观与在先注册图形商标构成近似的风险较高，建议换款" if conclusion == "HIGH"
                         else ("检索未见相同或近似注册，留档备查" if conclusion == "CLEAR"
                               else "检索结果需人工判断（图形近似度难以自动判定）")),
        similarity_level=level, conclusion=conclusion,
        evidence_url=f"https://tsdr.uspto.gov/#caseNumber=97{100000 + item_id}",
        operator_id=ADMIN_ID, note="线索级结论，不构成法律意见" if conclusion != "NONE" else "未做检索"))
    if n % 2 == 0:
        sink.append(dict(
            item_id=item_id, check_type="PATENT",
            query_terms=["dish rack design patent", "kitchen sink organizer"],
            source="Google Patents（演示检索记录）", searched_at=when,
            matches=[], images=None,
            similarity_note="未命中外观设计专利" if conclusion != "HIGH" else "命中一件外观设计专利，需回避设计要点",
            similarity_level="LOW" if conclusion == "CLEAR" else level,
            conclusion="CLEAR" if conclusion == "CLEAR" else conclusion,
            evidence_url=f"https://patents.google.com/?q=dish+rack+{item_id}",
            operator_id=ADMIN_ID, note=None))


def add_snapshots(item_id: int, price: float, cur: str, rank: int, blow: int, bhigh: int,
                  ful: str, n: int, sink: list[dict]) -> None:
    days = 10 + n % 5
    for d in range(days):
        drift = 1 + ((n + d) % 7 - 3) * 0.004
        status = "OK"
        note = None
        if (n + d) % 11 == 0:
            status = "LOGIN_REQUIRED"
            note = "该次采集被要求登录，价格与排名取不到（如实留空，不用昨日值冒充）"
        sink.append(dict(
            item_id=item_id, snapshot_date=(NOW - dt.timedelta(days=d + 1)).date(),
            price=None if status != "OK" else round(price * drift, 2), currency=cur,
            monthly_bought_text=f"月销 {blow}+" if status == "OK" else None,
            monthly_bought_low=blow if status == "OK" else None,
            monthly_bought_high=bhigh if status == "OK" else None,
            rank=None if status != "OK" else max(1, rank + (d % 5) * 17 - 40),
            fulfillment=ful, source_status=status, note=note,
            collected_at=ts(d + 1, dt.datetime(2026, 11, 18, 6, 0))))


# ══════════════════════════════════════════════════════════════════
# 4. 动态经营环境（M8）
# ══════════════════════════════════════════════════════════════════
def build_env() -> dict[str, list[dict]]:
    T: dict[str, list[dict]] = {k: [] for k in (
        "env_sources", "env_documents", "env_events", "cost_parameters",
        "cost_parameter_versions", "param_change_requests", "recalc_tasks",
        "strategy_profiles", "env_event_sources", "env_event_approvals",
        "env_event_versions", "scenario_runs")}

    sources = [
        (1, "USTR 官方公告", "GOV", "Office of the United States Trade Representative", "US", "USD", "箱", 0.95, True, "https://ustr.gov"),
        (2, "USITC 关税数据库", "GOV", "United States International Trade Commission", "US", "USD", "箱", 0.93, True, "https://usitc.gov"),
        (3, "CBP 海关与边境保护局", "GOV", "U.S. Customs and Border Protection", "US", "USD", "箱", 0.94, True, "https://cbp.gov"),
        (4, "欧盟税务与海关总署", "GOV", "European Commission Taxation and Customs", "EU", "EUR", "件", 0.90, True, "https://ec.europa.eu"),
        (5, "Freightos 运价指数", "INDUSTRY", "Freightos Baltic Index", "GLOBAL", "USD", "柜", 0.78, False, "https://fbx.freightos.com"),
        (6, "行业媒体《跨境物流观察》", "MEDIA", "跨境物流观察", "CN", "CNY", "kg", 0.55, False, "https://example-media.cn"),
        (7, "亚马逊卖家平台公告", "PLATFORM", "Amazon Seller Central", "GLOBAL", "USD", "件", 0.88, True, "https://sellercentral.amazon.com"),
        (8, "供应商书面报价", "SUPPLIER", "义乌市恒泰日用品厂", "CN", "CNY", "件", 0.62, False, "https://detail.1688.com"),
    ]
    for sid, name, stype, pub, regions, ccy, unit, cred, official, url in sources:
        T["env_sources"].append(dict(
            id=sid, name=name, source_type=stype, publisher=pub, regions=regions, currency=ccy,
            unit=unit, credibility=cred,
            credibility_basis=f"来源分级 {'官方' if official else '非官方'}；历史准确率 {cred:.0%}",
            typical_lag_hours=2 if official else 24, url=url, is_official=int(official),
            active=1, notes=None, data_source="TEST"))

    docs = [
        (1, 1, "USTR 关于对华 301 关税复审结果的公告", "POLICY", 6),
        (2, 2, "USITC 2026 年 11 月关税税率表更新", "TARIFF_TABLE", 2),
        (3, 5, "FBX 全球集装箱运价指数周报（第 46 周）", "FREIGHT_INDEX", 1),
        (4, 7, "亚马逊美国站 FBA 配送费调整通知（2027 年 1 月生效）", "PLATFORM_NOTICE", 3),
        (5, 4, "欧盟进口 VAT 征管细则（IOSS）更新", "POLICY", 0),
        (6, 6, "旺季空运运力紧张，华东至美西运价上涨", "MEDIA_REPORT", 0),
    ]
    doc_id = 0
    for sid, source_id, title, dtype, events in docs:
        doc_id += 1
        T["env_documents"].append(dict(
            id=doc_id, source_id=source_id, title=title, doc_type=dtype,
            filename=f"{dtype.lower()}-{doc_id}.pdf", storage_object_id=None,
            file_url=None, raw_text=f"{title}（演示数据：原文略，仅保留可核实的标题与来源链接）",
            text_hash=f"demo{tid_hash(title):08x}", period_start=(NOW - dt.timedelta(days=7)).date(),
            period_end=(NOW + dt.timedelta(days=30)).date(), valid_until=None,
            collected_at=ts(2 + doc_id), parse_status="PARSED", parse_note=None,
            parse_result={"events": events, "parser": "rule+llm"}, parser_version="2026.11",
            event_count=events, data_source="TEST", contains_test_data=True))

    events = [
        # (object, type, direction, pct, state, tier, claim, cred, countries, categories, effective_from, param_key, param_value, gaps)
        ("美国对华厨房用品 301 关税", "TARIFF", "UP", 0.25, "ACTUAL", "S1", "FACT", 0.94,
         ["US"], ["厨房用品"], 21, "duty.us.section301.rate", 0.25, None),
        ("美西海运运价（40HQ）", "FREIGHT", "UP", 0.18, "ACTUAL", "S2", "FACT", 0.81,
         ["US"], None, 30, "freight.sea.cny_per_cbm", 1180.0, None),
        ("美元兑人民币中间价", "FX", "UP", 0.012, "ACTUAL", "S1", "FACT", 0.90,
         None, None, 3, "fx.usd_cny", 7.1034, None),
        ("亚马逊美国站 FBA 配送费", "PLATFORM_FEE", "UP", 0.06, "ACTUAL", "S1", "FACT", 0.89,
         ["US"], None, 45, "platform.fee.amazon.fba_fulfillment", 0.06, None),
        ("欧盟 IOSS 进口 VAT 申报口径", "TAX", "UP", 0.0, "PENDING_VERIFICATION", "S1", "FACT", 0.72,
         ["DE", "FR", "IT", "ES"], None, 60, "tax.eu.ioss_rate", 0.21,
         ["适用范围仅给出成员国清单，未明确品类例外", "未见实施细则附件"]),
        ("旺季空运运价（华东→美西）", "FREIGHT", "UP", 0.32, "FORECAST", "S3", "FORECAST", 0.48,
         ["US"], None, 20, "freight.air.cny_per_kg", 38.5, None),
        ("某厨具品牌发起外观设计专利维权", "IP_EVENT", "UNKNOWN", None, "PENDING_VERIFICATION", "S3", "FACT", 0.41,
         ["US"], ["厨房用品"], 0, None, None,
         ["来源为行业媒体转述，未见法院文书", "未确认涉诉商品与我方货源是否同款"]),
        ("亚马逊佣金（Referral Fee）类目调整", "PLATFORM_FEE", "UP", 0.03, "ACTUAL", "S1", "FACT", 0.86,
         ["US"], ["家居收纳"], 15, "platform.fee.amazon.referral", 0.15, None),
        ("加拿大清关新增产品安全申报", "CUSTOMS", "UP", 0.0, "ACTUAL", "S1", "FACT", 0.88,
         ["CA"], None, 40, None, None, None),
        ("供应商锁价：硅胶件 Q4 报价", "SUPPLIER_QUOTE", "DOWN", 0.04, "ACTUAL", "S4", "FACT", 0.58,
         ["CN"], ["厨房用品"], 10, "supplier.silicone.unit_price", 6.80, None),
        ("日本站 JCT 税率调整传闻", "TAX", "UP", 0.02, "FORECAST", "S3", "FORECAST", 0.35,
         ["JP"], None, 90, "tax.jp.jct_rate", 0.10, None),
        ("印尼进口玩具类目限制", "REGULATION", "UP", 0.0, "ACTUAL", "S2", "FACT", 0.79,
         ["ID"], ["母婴用品"], 120, None, None, None),
    ]
    for i, (obj, etype, direction, pct, state, tier, claim, cred, countries, cats,
            eff_days, pkey, pval, gaps) in enumerate(events, start=1):
        approval = {"ACTUAL": "APPROVED" if i % 3 else "PENDING_APPROVAL",
                    "FORECAST": None, "PENDING_VERIFICATION": None}[state]
        T["env_events"].append(dict(
            id=i, doc_id=min(i, len(docs)), source_id=[1, 5, 2, 7, 4, 5, 6, 7, 3, 8, 5, 2][i - 1],
            event_type=etype, object_name=obj,
            change_text=f"{obj} {direction} {pct:.0%}" if pct else f"{obj}（口径变更）",
            direction=direction, change_pct=pct, change_value=None, currency="USD", unit=None,
            apply_countries=countries, apply_markets=countries, apply_categories=cats,
            apply_channels=None, apply_routes=None,
            effective_from=(NOW + dt.timedelta(days=eff_days)).date() if eff_days else NOW.date(),
            effective_to=None, claim_type=claim,
            claim_evidence=f"依据来源 #{[1, 5, 2, 7, 4, 5, 6, 7, 3, 8, 5, 2][i - 1]} 的原文摘要"
                           if state != "PENDING_VERIFICATION" else "仅有转述，缺少原始文书",
            credibility=cred, credibility_basis=f"{tier} 来源；六维加权 {cred:.2f}",
            cross_verified=int(tier == "S1"), cross_check_note="官方源与行业源交叉核对一致" if tier == "S1" else None,
            impact_level="HIGH" if (pct or 0) >= 0.15 else ("MEDIUM" if (pct or 0) >= 0.05 else "LOW"),
            impact_note="影响厨房/家居类目成本结构" if cats else "影响全类目物流成本",
            affected_item_estimate=12 if cats else 48,
            # 老字段 status 与 D1 的 event_state 双写保持自洽：
            # ACTUAL→CONFIRMED / FORECAST→FORECAST_ONLY / PENDING_VERIFICATION→NEW
            status={"ACTUAL": "CONFIRMED", "FORECAST": "FORECAST_ONLY",
                    "PENDING_VERIFICATION": "NEW", "REJECTED": "REJECTED",
                    "EXPIRED": "EXPIRED"}.get(state, "NEW"),
            structured_payload={"direction": direction, "pct": pct, "scope": countries},
            suggested_param_key=pkey, suggested_param_value=pval,
            data_source="TEST", contains_test_data=True,
            event_state=state, event_approval_status=approval, source_tier=tier,
            credibility_breakdown={"source_tier": tier, "official": int(tier in ("S1", "S2")),
                                   "cross_verified": int(tier == "S1"), "evidence": 0.8 if claim == "FACT" else 0.5},
            verification_gaps=gaps, require_second_source=int(tier in ("S3", "S4")),
            second_source_ok=int(tier in ("S1", "S2")),
            policy_json={"scope_countries": countries, "scope_categories": cats,
                         "authenticity": {"official": tier in ("S1", "S2")}},
            applicable_ok=None, applicable_note=None,
            verified_at=ts(2) if state == "ACTUAL" else None,
            approved_by=ADMIN_ID if approval == "APPROVED" else None,
            approved_at=ts(2) if approval == "APPROVED" else None,
            state_changed_at=ts(2 + i % 5), version=1))
        T["env_event_versions"].append(dict(
            event_id=i, version=1,
            snapshot={"status": {"ACTUAL": "CONFIRMED"}.get(state, "NEW"),
                      "event_state": state, "event_approval_status": approval,
                      "credibility": cred, "object_name": obj, "suggested_param_key": pkey},
            changed_fields=["event_state", "event_approval_status", "credibility"],
            change_reason="抽取入库初始快照（后续确认/驳回都会追加新版本）",
            contains_test_data=1, created_by=ADMIN_ID))
        T["env_event_sources"].append(dict(
            event_id=i, source_id=[1, 5, 2, 7, 4, 5, 6, 7, 3, 8, 5, 2][i - 1], doc_id=min(i, len(docs)),
            role="PRIMARY", source_tier=tier, independent=int(tier in ("S1", "S2")),
            quote=f"{obj}：来源原文摘要", url=None, published_at=ts(3 + i % 4), fetched_at=ts(2 + i % 4),
            note=None))
        if approval == "APPROVED":
            T["env_event_approvals"].append(dict(
                event_id=i, action="APPROVE", from_state="ACTUAL", to_state="ACTUAL",
                from_approval_status="PENDING_APPROVAL", to_approval_status="APPROVED",
                actor_id=ADMIN_ID, actor_role="RISK_OWNER", reason="官方来源已交叉核对，准予作为正式成本依据",
                decided_at=ts(2), submitted_by=ADMIN_ID, is_self_approval=0))
        elif approval == "PENDING_APPROVAL":
            T["env_event_approvals"].append(dict(
                event_id=i, action="SUBMIT", from_state="PENDING_VERIFICATION", to_state="ACTUAL",
                from_approval_status=None, to_approval_status="PENDING_APPROVAL",
                actor_id=ADMIN_ID, actor_role="RISK_OWNER", reason="提交判定为 ACTUAL",
                decided_at=ts(2), submitted_by=ADMIN_ID, is_self_approval=0))

    params = [
        ("fx.usd_cny", "美元兑人民币", 7.1034, "CNY", "RATE", 3, 1),
        ("fx.eur_cny", "欧元兑人民币", 7.7210, "CNY", "RATE", 3, 1),
        ("fx.gbp_cny", "英镑兑人民币", 9.0512, "CNY", "RATE", 3, 1),
        ("freight.air.cny_per_kg", "空运头程单价", 34.8, "CNY", "AMOUNT", 6, 0),
        ("freight.sea.cny_per_cbm", "海运头程单价（每立方）", 1180.0, "CNY", "AMOUNT", 5, 1),
        ("duty.us.section301.rate", "美国 301 关税税率", 0.25, "RATE", "RATE", 1, 1),
        ("platform.fee.amazon.referral", "亚马逊佣金比例", 0.15, "RATE", "RATE", 7, 1),
        ("platform.fee.amazon.fba_fulfillment", "FBA 配送费基准", 4.75, "USD", "AMOUNT", 7, 1),
        ("storage.amazon.monthly_cny_per_cbm", "亚马逊仓储费（每月每立方）", 168.0, "CNY", "AMOUNT", 7, 0),
        ("ad.reserve_rate", "广告预留比例", 0.10, "RATE", "RATE", 7, 1),
        ("margin.threshold.default", "默认利润门槛", 0.30, "RATE", "RATE", 7, 1),
        ("tax.eu.ioss_rate", "欧盟 IOSS 进口 VAT", 0.21, "RATE", "RATE", 4, 0),
    ]
    for pid, (key, label, val, ccy, vtype, sid, current) in enumerate(params, start=1):
        T["cost_parameters"].append(dict(
            id=pid, param_key=key, scope_sig="global", country=None, market=None, category=None,
            channel=None, route=None, asin=None, value=val, value_text=label, currency=ccy,
            unit=None, value_type=vtype, source_id=sid, event_id=None,
            evidence=f"来源 #{sid} 与行业报价交叉核对" if current else "仅单一非官方来源",
            credibility=0.9 if current else 0.55,
            effective_from=(NOW - dt.timedelta(days=20 + pid)).date(), effective_to=None,
            version=2 if pid % 3 else 1, approval_status="APPROVED" if current else "PENDING_APPROVAL",
            approved_by=ADMIN_ID if current else None,
            approved_at=ts(5) if current else None,
            is_current=1, superseded_by=None, data_source="TEST", contains_test_data=True))
        T["cost_parameter_versions"].append(dict(
            param_id=pid, param_key=key, scope_sig="global", version=1,
            old_value=round(val * 1.03, 4), new_value=val, old_value_type=vtype, new_value_type=vtype,
            change_pct=-0.0291, reason="按新一期来源更新", evidence=f"来源 #{sid}",
            source_event_id=None, request_id=None, operator_id=ADMIN_ID,
            operator_name="王强（运营）", approver_id=ADMIN_ID, approver_name="张伟（风控）",
            approved_at=ts(6), data_source="TEST"))

    reqs = [
        (1, "duty.us.section301.rate", 0.25, 0.30, "PENDING", "美国 301 关税上调，需人工确认适用品类后生效"),
        (2, "freight.sea.cny_per_cbm", 1180.0, 1290.0, "APPROVED", "海运旺季附加费，官方来源已核对"),
        (3, "tax.eu.ioss_rate", 0.21, 0.23, "BLOCKED", "来源为非官方媒体，且缺少实施细则，暂不生效"),
        (4, "supplier.silicone.unit_price", 7.10, 6.80, "APPROVED", "供应商书面锁价，Q4 有效"),
        (5, "platform.fee.amazon.referral", 0.15, 0.15, "REJECTED", "与现行规则一致，无变更必要"),
    ]
    for rid, key, old, new, status, reason in reqs:
        T["param_change_requests"].append(dict(
            id=rid, event_id=rid, param_key=key, scope_sig="global", scope="global",
            old_value=old, old_param_id=rid if rid <= len(params) else None,
            proposed_value=new, proposed_value_type="RATE", currency="CNY", unit=None,
            effective_from=(NOW + dt.timedelta(days=15)).date(),
            requested_by_type="AGENT", requested_by=ADMIN_ID, requested_at=ts(4),
            reason=reason, evidence=f"事件 #{rid} 与来源原文",
            credibility=0.9 if status == "APPROVED" else 0.45,
            impact={"affected_items": 48, "cost_delta_pct": 0.018, "margin_delta_pct": -0.012},
            status=status,
            blocked_reason="可信度 0.45 < 阈值 0.60，需补第二来源" if status == "BLOCKED" else None,
            decided_by=ADMIN_ID if status in ("APPROVED", "REJECTED") else None,
            decided_by_name="张伟（风控）" if status in ("APPROVED", "REJECTED") else None,
            decided_at=ts(3) if status in ("APPROVED", "REJECTED") else None,
            decision_note="同意生效" if status == "APPROVED" else ("无需变更" if status == "REJECTED" else None),
            result_param_id=rid if status == "APPROVED" else None, data_source="TEST"))

    tasks = [
        (1, "APPROVED", "运价指数更新，重算全类目头程", 48, "SUCCESS", 12),
        (2, "EVENT_RECALC", "美国 301 关税上调，重算厨房类目", 12, "FAILED", 0),
        (3, "EVENT_RECALC", "欧盟 IOSS 口径待验证，仅试算", 8, "RUNNING", 0),
        (4, "MANUAL", "汇率更新后手工触发全量重算（复算校验）", 48, "SUCCESS", 0),
    ]
    for tid, ttype, reason, affected, status, below in tasks:
        # 明细行要能直接驱动「重算影响」列表与单商品利润时间线：
        # old/new margin、是否跌破门槛、缺项变化、排名变化都必须自洽
        sample = []
        crossed = 0
        for i in range(1, min(affected, 8) + 1):
            old_m = round(0.302 + (i % 5) * 0.011, 4)
            drop = 0.035 if i % 3 == 0 else 0.006
            new_m = round(old_m - drop, 4)
            is_crossed = old_m >= 0.30 > new_m
            crossed += 1 if is_crossed else 0
            sample.append({
                "item_id": i, "old_margin": old_m, "new_margin": new_m,
                "new_cost": round(24.6 + i * 0.83, 2), "new_passes": new_m >= 0.30,
                "crossed_down": is_crossed, "new_missing_inputs": [],
                "rank_change": (i % 5) - 2,
            })
        if status == "SUCCESS" and tid == 4:
            below = crossed
        T["recalc_tasks"].append(dict(
            id=tid, trigger_type=ttype, trigger_event_id=tid if ttype == "EVENT_RECALC" else None,
            trigger_request_id=tid if ttype == "APPROVED" else None, reason=reason,
            scope=({"markets": [], "categories": ["厨房用品"]} if tid == 2
                   else {"markets": [], "categories": []}),
            param_versions={"fx.usd_cny": 2, "freight.sea.cny_per_cbm": 2},
            affected_item_count=affected, status=status,
            items={"count": affected, "sample": sample},
            below_threshold_count=below, started_at=ts(1), finished_at=ts(0.9) if status != "RUNNING" else None,
            contains_test_data=True, data_source="TEST", event_type=None,
            event_key=f"recalc-{tid}", mode="ACTUAL" if tid != 3 else "SIMULATE",
            async_task_id=None, affected_product_ids=[1, 2, 3, 4, 5], idempotency_hit=0,
            paused_at=None, attempts=1))

    strategies = [
        ("美国家居稳增长策略", "家居", "US", "US", "家居收纳", "AMAZON", 3, 0.30,
         {"market_trend": 0.35, "competition": 0.35, "profit": 0.30},
         {"min_monthly_bought": 300, "max_rank": 20000}, {"max_test_qty": 200}, "ACTIVE"),
        ("宠物用品进攻策略", "宠物", "US", "US", "宠物用品", "AMAZON", 2, 0.28,
         {"market_trend": 0.40, "competition": 0.25, "profit": 0.35},
         {"min_monthly_bought": 500, "max_rank": 10000}, {"max_test_qty": 300}, "ACTIVE"),
        ("欧洲站点保守试水", "家居", "EU", "DE", "全类目", "AMAZON", 1, 0.35,
         {"market_trend": 0.30, "competition": 0.40, "profit": 0.30},
         {"min_monthly_bought": 150, "max_rank": 30000}, {"max_test_qty": 100}, "DRAFT"),
        ("库存清理联动策略", "全类目", "GLOBAL", "US", "全类目", "ALL", 4, 0.22,
         {"market_trend": 0.20, "competition": 0.30, "profit": 0.50},
         {"min_monthly_bought": 100}, {"max_test_qty": 500}, "SUPERSEDED"),
    ]
    for i, (name, line, country, market, cat, channel, ver, thr, weights, gates, rules, status) in \
            enumerate(strategies, start=1):
        T["strategy_profiles"].append(dict(
            id=i, name=name, business_line=line, country=country, market=market, category=cat,
            channel=channel, version=ver, margin_threshold=thr, weights=weights, hard_gates=gates,
            rules=rules, status=status,
            approved_by=ADMIN_ID if status == "ACTIVE" else None,
            approved_by_name="张伟（风控）" if status == "ACTIVE" else None,
            approved_at=ts(10) if status == "ACTIVE" else None,
            change_note="首版" if ver == 1 else "上调趋势权重、下调竞争权重",
            data_source="TEST"))
    return T


def tid_hash(s: str) -> int:
    h = 0
    for ch in s:
        h = (h * 131 + ord(ch)) & 0xFFFFFFFF
    return h


# ══════════════════════════════════════════════════════════════════
# 5. 选品分析页（研究档案 / 来源 / 周事实 / 打分结果）
# ══════════════════════════════════════════════════════════════════
def build_scenarios(cost_rows: list[dict], items: list[dict]) -> list[dict]:
    """情景模拟（§7）：直接调用后端 simulate / monte_carlo，结构与接口返回值一致。

    早前这些行只由 `scripts/seed_env_dynamics.py` 生成，SQL 种子一灌就丢；
    现在 SQL 种子自己产，保证「一条命令灌数」后情景页也有真实可复算的结果。
    """
    from app.agents.product_selection.strategy import monte_carlo, simulate

    out: list[dict] = []
    for n, c in enumerate([c for c in cost_rows if c["item_id"] in (1, 2, 3)][:3], start=1):
        base = CostInput(
            mode=c["mode"], selling_price=c["selling_price"],
            price_currency=c["price_currency"], cost_currency="CNY",
            fx_rate=c["fx_rate"], unit_cost=c["unit_cost"], first_leg=c["first_leg"],
            last_leg=c["last_leg"], fulfillment_fee=c["fulfillment_fee"],
            storage_share=c["storage_share"],
            ad_plan="NONE" if not c["ad_reserve"] else "RESERVE_10PCT",
            ad_reserve=c["ad_reserve"], platform_fee_rate=c["platform_fee_rate"],
            threshold=0.30)
        item = next(x for x in items if x["id"] == c["item_id"])
        sim = simulate(base, threshold=0.30)
        mc = monte_carlo(base, iterations=400, seed=42, threshold=0.30)
        mc_row = {**mc, "results": {"MONTE_CARLO": mc}}
        m = mc_row["results"]["MONTE_CARLO"]
        out.append(dict(
            id=n * 2 - 1, item_id=c["item_id"], asin=item["asin"], title=item["title"],
            method="BASE", value_type="SIMULATED",
            base_param_versions={"fx.usd_cny": 2, "freight.sea.cny_per_cbm": 2},
            assumptions={"threshold": 0.30, "mode": c["mode"], "overrides": {},
                         "note": "假设由用户设定或采用系统默认；默认值不等于市场共识"},
            results=sim["results"],
            conclusion="；".join(f"{k}：{v['conclusion']}" for k, v in sim["results"].items()),
            uncertainty=sim["uncertainty"],
            inputs_source=f"selection_cost_models（商品 #{c['item_id']} 最新测算）+ cost_parameters 现行版本",
            iterations=None, seed=None, contains_test_data=1, data_source="TEST"))
        out.append(dict(
            id=n * 2, item_id=c["item_id"], asin=item["asin"], title=item["title"],
            method="MONTE_CARLO", value_type="SIMULATED",
            base_param_versions={"fx.usd_cny": 2, "freight.sea.cny_per_cbm": 2},
            assumptions={"threshold": 0.30, "mode": c["mode"], "overrides": {},
                         "note": "正态扰动假设（σ 可调），非真实分布拟合"},
            results=mc_row["results"],
            conclusion=(f"净利率 P10/P50/P90 = {m['margin_p10']}/{m['margin_p50']}/{m['margin_p90']}，"
                        f"跌破门槛概率 {m['prob_below_threshold']}"),
            uncertainty=("模拟结果，不是真实经营结果；输入来自历史测算记录与现行参数版本，"
                         "缺项路径被排除而非填零。"),
            inputs_source="同上（与 BASE 同一次测算输入）",
            iterations=400, seed=42, contains_test_data=1, data_source="TEST"))
    return out


def build_research() -> dict[str, list[dict]]:
    T: dict[str, list[dict]] = {k: [] for k in (
        "product_research_profiles", "product_research_sources",
        "product_weekly_facts", "product_selection_results")}
    cats = ["厨房用品", "宠物用品", "户外运动", "家居收纳", "母婴用品", "汽车配件",
            "美妆工具", "办公文具", "园艺工具", "健身器材", "家纺", "手机配件"]
    names = ["折叠沥水篮研究", "宠物饮水机研究", "露营桌椅研究", "浴室置物架研究",
             "婴儿餐盘研究", "车载支架研究", "化妆刷清洗垫研究", "桌面线缆盒研究",
             "修枝剪套装研究", "筋膜按摩枪研究", "纯棉毛巾研究", "液态硅胶手机壳研究"]
    for i, (cat, name) in enumerate(zip(cats, names), start=1):
        T["product_research_profiles"].append(dict(
            id=i, name=name, category=cat, target_platform="AMAZON",
            target_market=rng.choice(["US", "US", "US", "DE", "JP"]),
            status="REVIEWED" if i % 3 else "DRAFT", notes=None, data_source="TEST"))
        for k, stype in enumerate(["PLATFORM", "SUPPLIER", "TREND"], start=1):
            T["product_research_sources"].append(dict(
                id=len(T["product_research_sources"]) + 1, profile_id=i, source_type=stype,
                source_name={"PLATFORM": "Amazon Best Sellers 快照",
                             "SUPPLIER": "1688 同款货源报价",
                             "TREND": "Google Trends 12 个月曲线"}[stype],
                reference=f"https://example.com/{stype.lower()}/{i}",
                fetched_at=ts(2 + k), confidence=round(0.6 + k * 0.1, 2),
                payload={"note": "演示采集记录", "rows": rng.randint(20, 200)}))
        for w in range(12):
            qty = rng.randint(180, 900)
            revenue = round(qty * rng.uniform(18, 36), 2)
            comp = round(rng.uniform(0.3, 0.9), 2)
            T["product_weekly_facts"].append(dict(
                id=len(T["product_weekly_facts"]) + 1, profile_id=i,
                week_start=(NOW - dt.timedelta(weeks=12 - w)).date(),
                net_sales_qty=qty, net_revenue=revenue,
                gross_profit=round(revenue * rng.uniform(0.18, 0.42), 2),
                competition_index=comp, trend_score=round(rng.uniform(40, 92), 1),
                currency="USD", data_source="TEST"))
        trend = round(rng.uniform(45, 92), 1)
        comp_score = round(rng.uniform(35, 88), 1)
        profit_score = round(rng.uniform(40, 90), 1)
        total = round(trend * 0.35 + comp_score * 0.35 + profit_score * 0.30, 1)
        T["product_selection_results"].append(dict(
            id=i, profile_id=i, total_score=total,
            score_breakdown={"market_trend": {"score": trend, "weight": 0.35},
                             "competition": {"score": comp_score, "weight": 0.35},
                             "profit": {"score": profit_score, "weight": 0.30}},
            competition_score=comp_score, profit_score=profit_score, trend_score=trend,
            estimated_cost=round(rng.uniform(60, 140), 2),
            estimated_profit=round(rng.uniform(5, 22), 2), currency="USD",
            recommendation="PROCEED" if total >= 70 else ("HOLD" if total >= 55 else "REJECT"),
            has_unknown_cost=int(i % 5 == 0)))
    return T


# ══════════════════════════════════════════════════════════════════
# 6. 渲染 SQL
# ══════════════════════════════════════════════════════════════════
COMMON = {"id", "org_id", "created_at", "updated_at", "created_by", "updated_by"}


def sql_value(col: str, val, ctype: str) -> str:
    if val is None:
        return "NULL"
    if "INT" in ctype or "TINYINT" in ctype:
        try:
            return str(int(val))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"列 {col} 是 {ctype}，但拿到了非整数值 {val!r}") from exc
    if "DECIMAL" in ctype or "DOUBLE" in ctype or "FLOAT" in ctype:
        return f"{float(val):.6f}".rstrip("0").rstrip(".") if isinstance(val, float) else str(val)
    if ctype.startswith("JSON"):
        return "'" + json.dumps(val, ensure_ascii=False).replace("'", "''") + "'"
    if ctype.startswith("DATETIME") or ctype.startswith("TIMESTAMP"):
        if isinstance(val, str):
            return f"'{val}'"
        return "'" + val.strftime("%Y-%m-%d %H:%M:%S.%f") + "'"
    if ctype.startswith("DATE"):
        return "'" + (val.isoformat() if hasattr(val, "isoformat") else str(val)) + "'"
    s = str(val)
    if len(s) > 600 and ctype.startswith("VARCHAR"):
        s = s[:590]
    return "'" + s.replace("\\", "\\\\").replace("'", "''") + "'"


def finalize_row(table: str, row: dict, idx: int) -> dict:
    """补 OrgBase 公共列，并按 DDL 顺序重排（保证列序与建表语句一致）。"""
    out = dict(row)
    out.setdefault("id", idx)
    out.setdefault("org_id", ORG_ID)
    out.setdefault("created_at", NOW - dt.timedelta(days=6 + idx % 5, hours=3))
    out.setdefault("updated_at", NOW - dt.timedelta(days=1, hours=idx % 7))
    out.setdefault("created_by", ADMIN_ID)
    out.setdefault("updated_by", None)
    missing = [c for c in out if c not in DDL[table]]
    if missing:
        raise ValueError(f"{table}: 列 {missing} 不在 DDL 中")
    ordered = {c: out[c] for c in DDL[table] if c in out}
    for c, v in out.items():
        if c not in ordered:
            ordered[c] = v
    return ordered


def validate(tables: dict[str, list[dict]]) -> list[str]:
    errs: list[str] = []
    for table, rows in tables.items():
        cols = DDL.get(table)
        if not cols:
            errs.append(f"{table}: DDL 中不存在该表")
            continue
        for idx, row in enumerate(rows, start=1):
            for key in row:
                if key not in cols:
                    errs.append(f"{table}#{idx}: 列 {key} 不在表结构中")
            for col, meta in cols.items():
                if col in COMMON or meta["autoinc"]:
                    continue
                if not meta["nullable"] and not meta["has_default"] and row.get(col) is None:
                    errs.append(f"{table}#{idx}: 必填列 {col} 为空")
    # 三区计数
    items = tables["selection_items"]
    bucket = {}
    for it in items:
        bucket[it["bucket"]] = bucket.get(it["bucket"], 0) + 1
    if (bucket.get("CANDIDATE"), bucket.get("PENDING"), bucket.get("EXCLUDED")) != (18, 16, 14):
        errs.append(f"三区分布不符：{bucket}")
    # 枚举白名单
    stages = {"CRAWLED", "FILTERED", "AI_SCREENED", "SOURCING", "PROFIT", "RISK", "REVIEW", "DECIDED"}
    for it in items:
        if it["stage"] not in stages:
            errs.append(f"非法 stage: {it['stage']}")
        if it["bucket"] not in {"CANDIDATE", "PENDING", "EXCLUDED"}:
            errs.append(f"非法 bucket: {it['bucket']}")
        if it.get("fulfillment") not in (None, "FBA", "FBM", "UNKNOWN"):
            errs.append(f"非法 fulfillment: {it.get('fulfillment')}")
        if it.get("exclude_code") and it["bucket"] != "EXCLUDED":
            errs.append(f"非排除区商品带了 exclude_code: {it['id']}")
    # 候选区必须利润率达标且无 OPEN 问题
    q_open = {q["item_id"] for q in tables["selection_questions"] if q["status"] == "OPEN"}
    costs = {}
    for c in tables["selection_cost_models"]:
        costs.setdefault(c["item_id"], []).append(c)
    for it in items:
        if it["bucket"] == "CANDIDATE":
            if it["id"] in q_open:
                errs.append(f"候选区商品 {it['id']} 仍有 OPEN 问题")
            latest = (costs.get(it["id"]) or [None])[-1]
            if not latest or not latest["passes_threshold"]:
                errs.append(f"候选区商品 {it['id']} 测算未达标")
        if it["bucket"] == "PENDING" and it["id"] not in q_open:
            errs.append(f"待确认商品 {it['id']} 没有 OPEN 问题（会显得无缘无故待确认）")
    # 利润率用后端公式复算
    for c in tables["selection_cost_models"]:
        out = compute_cost(CostInput(
            mode=c["mode"], selling_price=float(c["selling_price"]),
            price_currency=c["price_currency"], cost_currency="CNY",
            fx_rate=c["fx_rate"], unit_cost=c["unit_cost"], first_leg=c["first_leg"],
            last_leg=c["last_leg"], fulfillment_fee=c["fulfillment_fee"],
            storage_share=c["storage_share"],
            ad_plan="UNKNOWN" if "ad_plan" in (c["missing_inputs"] or []) else
                    ("NONE" if not c["ad_reserve"] else "RESERVE_10PCT"),
            ad_reserve=c["ad_reserve"], platform_fee_rate=c["platform_fee_rate"], threshold=c["threshold"]))
        if out["margin"] != c["margin"]:
            errs.append(f"cost_model item={c['item_id']}: margin 与后端公式不一致 "
                        f"{c['margin']} != {out['margin']}")
    return errs


def emit(tables: dict[str, list[dict]], path: str) -> tuple[int, int]:
    order = list(tables.keys())
    lines = [
        "-- ============================================================================",
        "-- CrossBorder AI Hub · 选品域（M4）+ 动态经营环境（M8）演示数据（MySQL 业务主库）",
        f"-- 生成脚本：backend/scripts/gen_selection_demo_sql.py（seed={SEED}）",
        f"-- 生成时间：{NOW:%Y-%m-%d}",
        "--",
        "-- 为什么需要这份文件：seed/mysql-业务主库-模拟数据.sql 是通用填充器产物，",
        "-- 选品/环境这些枚举强约束的表会被填成 MOCK-bucket-1 / MOCK-market-1 之类，",
        "-- 前端三分区按枚举过滤永远为 0（表现为「页面没有数据」）。",
        "-- 本文件只覆盖这些表，且口径与后端一致（利润率可用 pricing.compute_cost 复算）。",
        "--",
        "-- ⚠️ 会 TRUNCATE 下列表，只对演示/测试库执行。",
        "-- 与 gen_mock_sql.py 的关系：该脚本已把下列表排除，二者不会互相覆盖。",
        "--",
        "-- 行数概览：",
    ]
    for t in order:
        lines.append(f"--   {t:<34}{len(tables[t]):>6} 行")
    total = sum(len(v) for v in tables.values())
    lines += [f"--   合计{'':<32}{total:>6} 行 / {len(order)} 张表", "--",
              "-- 导入：mysql --default-character-set=utf8mb4 ... crossborder_biz < 本文件",
              "-- ============================================================================",
              "", "SET NAMES utf8mb4;", "SET FOREIGN_KEY_CHECKS = 0;", ""]
    for t in order:
        lines.append(f"TRUNCATE TABLE `{t}`;")
    lines.append("")
    for t in order:
        rows = [finalize_row(t, r, i) for i, r in enumerate(tables[t], start=1)]
        tables[t] = rows
        if not rows:
            continue
        lines.append(f"-- ---------------------------------------------------------------- {t}（{len(rows)} 行）")
        cols = [c for c in DDL[t] if c in rows[0]]
        collist = ", ".join(f"`{c}`" for c in cols)
        for chunk in [rows[i:i + 100] for i in range(0, len(rows), 100)]:
            lines.append(f"INSERT INTO `{t}` ({collist}) VALUES")
            vals = []
            for r in chunk:
                vals.append("(" + ", ".join(sql_value(c, r[c], DDL[t][c]["type"]) for c in cols) + ")")
            lines.append(",\n".join(vals) + ";")
        lines.append("")
    lines.append("SET FOREIGN_KEY_CHECKS = 1;")
    lines.append("")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return total, len(order)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT_PATH)
    ap.add_argument("--check", action="store_true", help="只自检，不写文件")
    args = ap.parse_args()

    tables: dict[str, list[dict]] = {}
    for part in (build_selection(), build_env(), build_research()):
        for k, v in part.items():
            tables.setdefault(k, []).extend(v)
    tables["scenario_runs"] = build_scenarios(tables["selection_cost_models"],
                                             tables["selection_items"])

    errs = validate(tables)
    if errs:
        print(f"自检失败，共 {len(errs)} 条：", file=sys.stderr)
        for e in errs[:30]:
            print("  " + e, file=sys.stderr)
        return 2
    print("自检通过：列名/必填/枚举/三区分布/利润率复算 全部一致")
    if args.check:
        return 0
    total, ntab = emit(tables, args.out)
    print(f"已生成 {args.out}")
    print(f"  {ntab} 张表 / {total} 行")
    for t in tables:
        print(f"    {t:<34}{len(tables[t]):>5}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
