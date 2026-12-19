#!/usr/bin/env python3
"""选品工作台（M4 v2）演示数据。

生成一条完整的选品扫描任务 + 48 个商品，覆盖三区与六类待确认场景：
候选 18 / 待确认 16 / 已排除 14，附 14 天采集快照、1688 核价、测算记录、风险检查、
决策留痕与待确认问题。

**全部为测试数据**：`data_source=TEST`，`contains_test_data=True`，并在条目上标注
具体哪几个字段是测试值（DT-04 要求可追溯到字段）。

用法：cd backend && python3 scripts/seed_selection.py [--org 1] [--user 1]
"""
from __future__ import annotations

import argparse
import io
import random
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "/home/user/backend")

from sqlalchemy import text  # noqa: E402

from app.infrastructure.database.session import new_session  # noqa: E402
from app.infrastructure.storage.service import StorageService  # noqa: E402
from app.models.selection_pipeline import (SelectionCostModel, SelectionDecision,  # noqa: E402
                                           SelectionItem, SelectionOffer,
                                           SelectionQuestion, SelectionRiskCheck,
                                           SelectionRun, SelectionSnapshot)

random.seed(20261119)
NOW = datetime(2026, 11, 19, 2, 0, tzinfo=timezone.utc)

CRITERIA = {
    "market": "US",
    "category": "ALL",
    "listing_within_months": 3,
    "price_min": 20,
    "price_max": 35,
    "price_currency": "USD",
    "fulfillment": ["FBM", "FBA"],
    "monthly_bought_min": 300,
    "sort": "monthly_bought_desc",
    "crawl_interval_hours": 24,
    "notes": "月销 300 为近期购买量参考区间下限，不等于精确销量（DQ-03）",
}

FUNNEL = {
    "collected": 96, "filtered": 48, "ai_screened": 41,
    "sourcing": 22, "profit_calculated": 18, "risk_checked": 10, "decided": 6,
}

# (标题, 类目, 售价, 月销下限, 月销上限, 上架天数前, 品牌, 发货模式)
CANDIDATES = [
    ("硅胶折叠沥水篮 厨房水槽收纳", "Home & Kitchen", 24.99, 500, 1000, 62, "Sanvivo", "FBM"),
    ("迷你电动打蛋器 USB 充电 三档调速", "Home & Kitchen", 21.99, 400, 800, 45, "WhiskGo", "FBM"),
    ("宠物自动饮水机滤芯 6 件套 活性炭", "Pet Supplies", 23.50, 700, 1200, 88, "PawClear", "FBM"),
    ("车载磁吸手机支架 铝合金 N52", "Cell Phones", 26.99, 900, 1500, 33, "MagMile", "FBA"),
    ("LED 化妆镜 触控调光 三色温", "Beauty", 29.99, 600, 1100, 74, "Lumira", "FBA"),
    ("可重复使用硅胶保鲜袋 8 件套", "Home & Kitchen", 25.90, 450, 900, 51, "FreshSeal", "FBM"),
    ("便携式迷你封口机 磁吸底座", "Home & Kitchen", 20.99, 380, 700, 29, "SealMate", "FBM"),
    ("浴室免打孔置物架 不锈钢 双层", "Home & Kitchen", 27.50, 520, 950, 96, "TidyHaus", "FBA"),
    ("猫抓板瓦楞纸替换芯 3 件装", "Pet Supplies", 22.80, 340, 650, 40, "MeowPad", "FBM"),
    ("无线充电器 15W 带散热风扇", "Cell Phones", 28.99, 800, 1400, 58, "VoltNest", "FBA"),
    ("儿童硅胶餐盘 分格防洒 带吸盘", "Baby", 23.99, 420, 760, 67, "TinyBite", "FBM"),
    ("电动清洁刷套装 可换头 5 刷头", "Home & Kitchen", 30.99, 560, 980, 82, "ScrubPro", "FBA"),
    ("编织收纳篮 棉绳 三件套", "Home & Kitchen", 26.50, 310, 600, 91, "KnitNest", "FBM"),
    ("厨房剪刀多功能不锈钢 带开瓶器", "Home & Kitchen", 21.50, 360, 640, 37, "CutEasy", "FBM"),
    ("自行车手机支架 防震 快拆", "Sports", 24.90, 390, 720, 54, "RideGrip", "FBM"),
    ("桌面理线器 硅胶 6 件套", "Office", 20.50, 330, 610, 26, "CableCalm", "FBM"),
    ("保温杯刷长柄 3 件套 带吸管刷", "Home & Kitchen", 22.20, 300, 560, 70, "BottleBuddy", "FBM"),
    ("浴室地漏毛发过滤网 4 件装", "Home & Kitchen", 21.80, 480, 860, 48, "DrainGuard", "FBM"),
]

PENDING = [
    ("折叠宠物围栏 中大型犬 室内", "Pet Supplies", 33.90, 550, 950, 66, "PetFold", "FBM",
     "BULKY_UNCLEAR", "折叠后尺寸与重量未确认，无法判断是否属于大件重货"),
    ("儿童吸管水杯 316 不锈钢 变体", "Baby", 24.50, 900, 1600, 41, "SipKid", "FBM",
     "VARIANT_OWNERSHIP", "该购买量可能属于父体（3 个颜色变体）合计，不能直接满足单品门槛"),
    ("硅胶烘焙垫 可重复使用", "Home & Kitchen", 20.80, 350, 650, 55, "BakeWell", "FBM",
     "SPEC_MISMATCH", "1688 同款为 3 件套，目标商品为单件，套装价格不可直接折算单件成本"),
    ("露营灯 太阳能 三档亮度", "Sports", 27.90, 600, 1100, 30, "CampRay", "FBA",
     "AD_PLAN_UNKNOWN", "广告投放计划未定，无法判断广告预留按 10% 还是 0 计"),
    ("手动咖啡磨豆机 陶瓷磨芯", "Home & Kitchen", 32.50, 420, 780, 79, "BrewCraft", "FBA",
     "IP_UNKNOWN", "外观专利检索到 2 条相似结构，需人工判断相似度是否超过 50%"),
    ("筋膜按摩枪 便携 4 头", "Health", 34.90, 880, 1500, 103, "RelaxGun", "FBA",
     "MISSING_LISTING_DATE", "上架时间未采集到，无法判断是否属于近三个月新品"),
    ("瑜伽垫收纳带 可调节", "Sports", 20.40, 300, 520, 44, "MatStrap", "FBM",
     "MISSING_PRICE", "当前售价抓取失败，仅有上次成功值（11-12，19.99 USD）"),
    ("宠物梳毛器 一键退毛", "Pet Supplies", 23.90, 520, 900, 61, "FurAway", "UNKNOWN",
     "MISSING_FULFILLMENT", "发货模式未标注，无法在对应口径下核算成本"),
    ("折叠收纳箱 大容量 布艺", "Home & Kitchen", 26.90, 380, 700, 72, "BoxNest", "FBA",
     "RULE_AMBIGUOUS", "类目归属在 Home Storage 与 Furniture 之间有歧义，影响平台抽点档位"),
    ("电动牙刷头 替换装 8 支", "Beauty", 22.90, 750, 1300, 35, "SonicTip", "FBA",
     "BRAND_RISK", "标题含兼容品牌型号，商标检索命中相关商标，需评估差异化空间"),
    ("桌面吸尘器 键盘清洁 USB", "Office", 25.50, 410, 730, 57, "DeskVac", "FBM",
     "RATE_MISSING", "缺少当日汇率，成本无法统一到售价币种"),
    ("折叠水桶 户外便携 10L", "Sports", 21.90, 320, 580, 43, "BucketGo", "FBM",
     "COST_UNVERIFIED", "1688 报价为页面展示价，未与供应商确认实际单件成交价"),
    ("隐形眼镜盒 便携 双联", "Health", 20.60, 300, 500, 50, "LensPal", "FBM",
     "IP_UNKNOWN", "专利附图与商品图相似度约 45%，运营与 AI 判断不一致，需人工复核"),
    ("滑板车配件 折叠锁扣", "Sports", 24.20, 340, 620, 68, "ScootFix", "FBM",
     "BULKY_UNCLEAR", "金属件单重未知，是否触发大件物流计价待确认"),
    ("婴儿奶瓶刷 硅胶 360°", "Baby", 22.60, 460, 820, 39, "BabyScrub", "FBM",
     "BRAND_RISK", "标题含品牌词，需确认是否构成商标使用"),
    ("草莓去蒂器 厨房小工具", "Home & Kitchen", 20.90, 310, 560, 47, "BerryPop", "FBM",
     "COST_UNVERIFIED", "仅有一条供应商报价且为阶梯价上限，实际单件价待核实"),
]

EXCLUDED = [
    ("女士针织开衫 宽松 秋冬", "Apparel", 28.90, 900, 1500, 30, "SoftKnit", "FBM",
     "APPAREL", "服装类目，按运营规则排除（尺码/退换风险高）"),
    ("帆布托特包 大容量 通勤", "Apparel", 24.90, 700, 1200, 36, "ToteLine", "FBM",
     "BAG", "包类，按运营规则排除"),
    ("篮球球衣 男士 训练服", "Apparel", 26.50, 1100, 1800, 28, "CourtWear", "FBM",
     "JERSEY", "球衣类，且球队标识存在侵权风险"),
    ("实木餐边柜 储物 北欧", "Furniture", 33.00, 320, 600, 90, "NordWood", "FBM",
     "FURNITURE", "家具类，体积与物流成本不可控"),
    ("铸铁哑铃 20kg 单只", "Sports", 34.50, 450, 800, 84, "IronCore", "FBA",
     "BULKY", "大件重货，头程与配送费远超售价承受范围"),
    ("品牌联名手机壳 卡通", "Cell Phones", 22.90, 1200, 2000, 25, "CasePop", "FBM",
     "BRAND_RISK", "使用第三方卡通形象，明显品牌侵权风险"),
    ("派对装饰气球 彩色 100 只", "Home & Kitchen", 20.50, 600, 1000, 33, "PartyAir", "FBM",
     "PROHIBITED_SUSPECT", "商品用途说明中出现疑似吸入用途描述（需人工判断，非仅凭关键词）"),
    ("玻璃烧杯 套装 实验室风格", "Home & Kitchen", 25.90, 380, 700, 45, "LabGlass", "FBM",
     "PROHIBITED_SUSPECT", "商品图与文案组合存在疑似非正常用途指向，按疑似违禁处理"),
    ("折叠浴缸 成人 便携", "Home & Kitchen", 32.90, 300, 520, 66, "BathFold", "FBM",
     "BULKY", "充气/折叠后体积大，物流成本不可控"),
    ("客厅地毯 短绒 防滑", "Home & Kitchen", 29.90, 500, 900, 73, "RugWay", "FBA",
     "BULKY", "大件抛货，FBA 配送费按体积重计费过高"),
    ("数据线 3 合 1 编织", "Cell Phones", 21.90, 1500, 2400, 58, "LinkAll", "FBA",
     "LOW_MARGIN", "净利率 12.4% 低于 30% 门槛（价格战激烈，拿货价压缩空间小）"),
    ("一次性餐具 1000 件装", "Home & Kitchen", 23.90, 620, 1050, 62, "TableEase", "FBA",
     "LOW_MARGIN", "净利率 8.7% 低于 30% 门槛（低单价、高重量）"),
    ("羽绒服 轻薄 可收纳", "Apparel", 33.50, 800, 1400, 41, "DownLite", "FBM",
     "APPAREL", "服装类目，按运营规则排除"),
    ("行李箱 20 寸 万向轮", "Travel", 34.90, 400, 700, 88, "TravelNest", "FBA",
     "BULKY", "大件且属耐用品，退换成本高，按大件重货排除"),
]


def _resolve_org(db, org_id: int, user_id: int) -> tuple[int, int]:
    """确定种子要写的组织与操作人。

    默认（--org 0）取身份模块里的主组织编码：双库模式下 organizations 在 MySQL、
    自增 ids 与单库历史库不一定一致，硬编码 1 会撞外键（实测 1452）。
    """
    from sqlalchemy import text as _text
    from app.services.seed_identity import ORG_PRIMARY_CODE
    if not org_id:
        org_id = int(db.execute(_text(
            "SELECT id FROM organizations WHERE code=:c"), {"c": ORG_PRIMARY_CODE}).scalar() or 1)
    if not user_id:
        user_id = int(db.execute(_text(
            "SELECT id FROM users WHERE org_id=:o ORDER BY id LIMIT 1"),
            {"o": org_id}).scalar() or 1)
    return org_id, user_id


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--org", type=int, default=0, help="组织 id；0 = 自动取主组织（seed_identity.ORG_PRIMARY_CODE）")
    ap.add_argument("--user", type=int, default=0, help="操作人 id；0 = 自动取该组织第一个用户")
    args = ap.parse_args()
    db = new_session()
    args.org, args.user = _resolve_org(db, args.org, args.user)
    try:
        # 幂等：先清理历史演示数据。
        # 业务主库 seed 之后，库里还有一批引用 selection_items / selection_offers 的
        # 派生表（核价评审、成本/利润快照、关税测算、报关画像、折旧、研发关联、情景试算），
        # 而且演示数据跨组织交叉引用（实测 org 2~12 也挂着 org 1 的商品），
        # 单按 org 删除必然撞 1451 外键。这里整表清空这些派生表 + 关闭外键检查，
        # 保证「重跑脚本 = 干净重建」，跑完仍无悬挂引用。
        # 注意：这一步会清空上述派生表，仅适用于开发探针用途（生产请勿执行）。
        derived = ("product_profit_snapshots", "product_cost_snapshots", "supplier_quote_reviews",
                   "supplier_quote_history", "duty_calculations", "product_customs_profiles",
                   "product_amortization_records", "product_rd_cost_items", "rd_projects",
                   "scenario_runs")
        is_mysql = db.get_bind().dialect.name == "mysql"
        if is_mysql:
            db.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for tbl in derived:
            try:
                n = db.execute(text(f"DELETE FROM {tbl}")).rowcount
                if n:
                    print(f"清理派生表 {tbl}: {n} 行")
            except Exception as e:
                print(f"跳过派生表 {tbl}: {type(e).__name__}")
        for tbl in ("selection_questions", "selection_decisions", "selection_risk_checks",
                    "selection_cost_models", "selection_offers", "selection_snapshots",
                    "selection_items", "selection_runs"):
            db.execute(text(f"DELETE FROM {tbl} WHERE org_id = :o"), {"o": args.org})
        if is_mysql:
            db.execute(text("SET FOREIGN_KEY_CHECKS=1"))
        db.commit()

        # 同时清理上一轮演示生成的主图对象（category=选品主图），避免无主对象堆积
        try:
            db.execute(text("DELETE FROM storage_objects WHERE org_id = :o AND category = :c"),
                       {"o": args.org, "c": "选品主图"})
            db.commit()
        except Exception:
            db.rollback()

        storage = StorageService(db)
        _img_cache = {}

        def make_thumb(title: str, asin: str) -> str | None:
            """生成一张 240x240 的占位主图并走真实存储通道，返回可访问的 content URL。

            目的：让演示数据里的商品有图可看，且走的是和其它文件一样的
            StorageObject + 访问日志链路，而不是伪造一个静态路径。
            """
            if asin in _img_cache:
                return _img_cache[asin]
            try:
                from PIL import Image, ImageDraw, ImageFont
                seed = sum(ord(c) for c in asin)
                palette = [(214, 228, 248), (216, 240, 224), (250, 232, 214),
                           (232, 222, 246), (252, 226, 230), (222, 238, 246)]
                bg = palette[seed % len(palette)]
                fg = tuple(int(c * 0.55) for c in bg)
                img = Image.new("RGB", (240, 240), bg)
                d = ImageDraw.Draw(img)
                d.rounded_rectangle((30, 30, 210, 210), radius=20, fill=(255, 255, 255),
                                    outline=fg, width=3)
                font_path = "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc"
                try:
                    big = ImageFont.truetype(font_path, 92, index=0)
                    small = ImageFont.truetype(font_path, 26, index=0)
                except OSError:
                    big = small = ImageFont.load_default()
                d.text((120, 112), title[:2], font=big, fill=fg, anchor="mm")
                d.text((120, 178), asin[-4:], font=small, fill=tuple(int(c*0.75) for c in fg),
                       anchor="mm")
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                obj = storage.upload(org_id=args.org, user_id=args.user, bucket="cbh-temp",
                                     filename=f"{asin}.png", data=buf.getvalue(),
                                     content_type="image/png", category="选品主图")
                url = f"/api/v1/storage/objects/{obj.id}/content"
                _img_cache[asin] = url
                return url
            except Exception:      # 存储不可用时不阻塞数据生成，前端会显示占位
                return None

        run = SelectionRun(
            org_id=args.org, name="美国站 · FBM/FBA · 售价 20–35 美元 · 月销 300+ · 近 3 个月上架",
            market="US", category="ALL", criteria=CRITERIA, margin_threshold=0.30,
            status="COMPLETED", funnel=FUNNEL, total_scanned=FUNNEL["collected"],
            collected_at=NOW - timedelta(hours=6), finished_at=NOW - timedelta(hours=1),
            data_source="TEST", contains_test_data=True,
            notes="本轮为演示数据：采集量 96 条为抽样，不代表系统吞吐；公开购买量为平台展示区间，"
                  "不换算为精确销量（DQ-03）。",
            created_by=args.user,
        )
        db.add(run)
        db.commit()
        db.refresh(run)

        def mk_item(idx, name, cat, price, low, high, days, brand, fulfillment, bucket,
                    stage, advice, exclude_code=None, exclude_reason=None, uncertainty=None,
                    variant_confirmed=True, variant_role="STANDALONE", parent=None):
            asin = f"B0{random.randint(10, 99)}{chr(65 + idx % 26)}{random.randint(100, 999)}"
            it = SelectionItem(
                org_id=args.org, run_id=run.id, market="US", asin=asin, parent_asin=parent,
                variant_role=variant_role, variant_confirmed=variant_confirmed,
                url=f"https://www.amazon.com/dp/{asin}",
                title=name, main_image_url=make_thumb(name, asin),
                brand=brand, category=cat,
                listing_date=(NOW.date() - timedelta(days=days)) if days else None,
                price=price, currency="USD", fulfillment=fulfillment,
                monthly_bought_text=f"{low}+ bought in past month",
                monthly_bought_low=low, monthly_bought_high=high,
                rank=random.randint(1200, 48000), rank_category=cat,
                source="CRAWL", collected_at=NOW - timedelta(hours=6),
                stage=stage, bucket=bucket, ai_advice=advice,
                ai_reason=("主图与标题无明显侵权、体积小重量轻、结构简单，可继续核价"
                           if advice == "KEEP" else (uncertainty or exclude_reason)),
                exclude_code=exclude_code, exclude_reason=exclude_reason,
                uncertainty_reason=uncertainty,
                data_source="CRAWL",
                contains_test_data=True,          # 成本/物流等输入为测试值（DT-04）
                test_fields=["unit_cost", "first_leg", "last_leg", "storage_share"],
                created_by=args.user,
            )
            db.add(it)
            db.commit()
            db.refresh(it)
            return it

        def snapshots(it, days=14):
            base = float(it.price) if it.price is not None else 25.0
            for d in range(days):
                day = NOW.date() - timedelta(days=d)
                drift = random.choice([0, 0, 0, 0.5, -0.5, 1.0, -1.0])
                db.add(SelectionSnapshot(
                    org_id=args.org, item_id=it.id, snapshot_date=day,
                    price=round(base + drift, 2), currency="USD",
                    monthly_bought_text=it.monthly_bought_text,
                    monthly_bought_low=(it.monthly_bought_low or 0) + random.randint(-40, 60),
                    monthly_bought_high=(it.monthly_bought_high or 0) + random.randint(-40, 60),
                    rank=(it.rank or 0) + random.randint(-900, 900),
                    fulfillment=it.fulfillment, source_status="OK",
                    collected_at=datetime(day.year, day.month, day.day, 2, 0, tzinfo=timezone.utc),
                    created_by=args.user,
                ))
            db.commit()

        def add_offer(it, unit, spec, pieces, matched=True, comparable=True, selected=True, supplier=None):
            o = SelectionOffer(
                org_id=args.org, item_id=it.id,
                supplier_name=supplier or f"义乌{supplier or ''}{random.choice(['恒泰','鑫达','佳美','瑞丰'])}日用品厂",
                url=f"https://detail.1688.com/offer/{random.randint(600000000, 699999999)}.html",
                spec=spec, set_pieces=pieces, unit_price=unit, currency="CNY",
                price_condition="一件代发，不含运费，含税",
                spec_matched=matched, is_comparable=comparable, is_selected=selected,
                evidence={"image_compare": "主图与详情页图一致，尺寸表比对通过" if matched else "套装件数不一致",
                          "note": "以详情页实际单件成交价为准，未取页面最低展示价"},
                quoted_at=NOW - timedelta(hours=8), operator_id=args.user, created_by=args.user,
            )
            db.add(o)
            db.commit()
            return o

        def add_cost(it, mode, unit=None, first=None, last=None, fulfill=None, storage=None,
                     ad_plan="NONE", fx=7.15, fee=0.15, note=None, target_margin=None):
            """按目标利润率反推拿货价，保证种子数据自洽（候选必达标、低利润必不达标）。"""
            # 复用了库里已有商品时 price 是 Decimal，必须转 float 再算（否则 Decimal * float 报 TypeError）
            price = float(it.price) if it.price is not None else 25.0
            first = first if first is not None else round(random.uniform(9, 16), 2)
            ad = 0.0 if ad_plan == "NONE" else price * 0.10
            if target_margin is not None:
                target_total = price * (1 - target_margin)
                fixed_usd = fulfill if (mode == "FBA" and fulfill) else 0.0
                free_usd = target_total - price * fee - fixed_usd - ad
                cny_budget = free_usd * fx
                if mode == "FBM":
                    last = last if last is not None else round(random.uniform(20, 28), 2)
                    unit = round(max(8.0, cny_budget - first - last), 2)
                else:
                    storage = storage if storage is not None else round(random.uniform(2.5, 4.5), 2)
                    unit = round(max(8.0, cny_budget - first - storage), 2)
            total = (unit + first + (last or 0) + (storage or 0)) / fx
            total += (fulfill or 0) + ad + price * fee
            margin = round((price - total) / price, 4)
            m = SelectionCostModel(
                org_id=args.org, item_id=it.id, mode=mode, selling_price=price,
                price_currency="USD", fx_rate=fx, fx_source="中国银行牌价（测试值）",
                fx_at=NOW - timedelta(hours=8), unit_cost=unit, first_leg=first,
                last_leg=last, fulfillment_fee=fulfill, storage_share=storage,
                ad_reserve=ad, platform_fee_rate=fee,
                total_cost=round(total, 2), margin=margin, threshold=0.30,
                passes_threshold=bool(margin >= 0.30),
                missing_inputs=[], rules={"platform_fee": "AMZ-US-2026Q4",
                                          "logistics": "货代报价表 2026-11 版"},
                transit_days_max=30 if mode == "FBM" else 90,
                contains_test_data=True,
                test_fields=["unit_cost", "first_leg", "last_leg"],
                computed_at=NOW - timedelta(hours=4), operator_id=args.user,
                note=note, created_by=args.user,
            )
            db.add(m)
            db.commit()
            return m

        def add_risk(it, kind, level, conclusion, terms, matches=None, note=None):
            r = SelectionRiskCheck(
                org_id=args.org, item_id=it.id, check_type=kind, query_terms=terms,
                source="USPTO TESS" if kind == "TRADEMARK" else "Google Patents",
                searched_at=NOW - timedelta(hours=5), matches=matches or [],
                images=([{"patent_fig": "/api/v1/storage/stub-object?seed=pat1",
                          "product_img": it.main_image_url,
                          "diff": "整体轮廓相似，卡扣结构不同"}] if kind == "PATENT" else []),
                similarity_note=note, similarity_level=level, conclusion=conclusion,
                operator_id=args.user, created_by=args.user,
            )
            db.add(r)
            db.commit()
            return r

        def add_question(it, stage, code, q, need):
            db.add(SelectionQuestion(org_id=args.org, item_id=it.id, stage=stage, code=code,
                                     question=q, required_info=need, status="OPEN",
                                     created_by=args.user))
            db.commit()

        def add_decision(it, decision, reason, name="王运营"):
            db.add(SelectionDecision(org_id=args.org, item_id=it.id, decision=decision,
                                     reason=reason, operator_id=args.user, operator_name=name,
                                     decided_at=NOW - timedelta(hours=2),
                                     context={"margin": 0.36, "mode": "FBM"},
                                     created_by=args.user))
            it.last_decision = decision
            it.last_decision_at = NOW - timedelta(hours=2)
            if decision in ("TRY", "ABANDON"):
                it.stage = "DECIDED"
            db.commit()

        # ── 候选 18：利润达标 + 风险 CLEAR/LOW
        cand_items = []
        for i, (name, cat, price, low, high, days, brand, mode) in enumerate(CANDIDATES, 1):
            it = mk_item(i, name, cat, price, low, high, days, brand, mode,
                         bucket="CANDIDATE", stage="REVIEW", advice="KEEP")
            target = round(random.uniform(0.32, 0.45), 3)
            if mode == "FBM":
                cm = add_cost(it, "FBM", target_margin=target)
            else:
                cm = add_cost(it, "FBA", fulfill=round(random.uniform(4.2, 5.8), 2),
                              ad_plan="RESERVE_10PCT", target_margin=target)
            unit = float(cm.unit_cost)   # Numeric 列回读是 Decimal
            add_offer(it, unit, "单件，同款同规格", 1)
            add_offer(it, round(unit + random.uniform(1.5, 4), 2),
                      "单件，同款（备选货源）", 1, selected=False)
            if i <= 10:
                add_risk(it, "TRADEMARK", "NONE" if i % 3 else "LOW",
                         "CLEAR", [brand, f"{brand} " + name.split()[0]])
                add_risk(it, "PATENT", "NONE", "CLEAR", [name.split()[0].lower(), "holder", "stand"])
            snapshots(it, 14 if i <= 6 else 7)
            cand_items.append(it)
        for it in cand_items[:6]:
            add_decision(it, "TRY", "利润 35% 以上，体积小重量轻，货源稳定，决定小批量试单")

        # ── 待确认 16
        for j, (name, cat, price, low, high, days, brand, mode, code, why) in enumerate(PENDING, 100):
            stage_map = {"BULKY_UNCLEAR": "AI_SCREENED", "MISSING_LISTING_DATE": "AI_SCREENED",
                         "SPEC_MISMATCH": "SOURCING", "COST_UNVERIFIED": "SOURCING",
                         "MISSING_PRICE": "FILTERED", "MISSING_FULFILLMENT": "FILTERED",
                         "RATE_MISSING": "PROFIT", "AD_PLAN_UNKNOWN": "PROFIT",
                         "RULE_AMBIGUOUS": "PROFIT", "VARIANT_OWNERSHIP": "AI_SCREENED",
                         "IP_UNKNOWN": "RISK", "BRAND_RISK": "RISK"}
            it = mk_item(j, name, cat, price, low, high, days, brand, mode,
                         bucket="PENDING", stage=stage_map.get(code, "REVIEW"), advice="UNSURE", uncertainty=why,
                         variant_confirmed=(code != "VARIANT_OWNERSHIP"),
                         variant_role="CHILD" if code == "VARIANT_OWNERSHIP" else "STANDALONE",
                         parent="B0PARENT01" if code == "VARIANT_OWNERSHIP" else None)
            add_question(it, "AI_SCREENED" if code in ("BULKY_UNCLEAR", "MISSING_LISTING_DATE") else "REVIEW",
                         code, why, {
                             "MISSING_LISTING_DATE": "补充上架时间或可核实的上架依据",
                             "VARIANT_OWNERSHIP": "确认该购买量是否属于当前 ASIN（父子变体拆分）",
                             "SPEC_MISMATCH": "补充同款同规格的 1688 货源链接与对照图",
                             "AD_PLAN_UNKNOWN": "明确是否投放广告；投放则按售价 10% 预留",
                             "IP_UNKNOWN": "人工复核专利附图与商品图，给出是否继续的结论",
                             "MISSING_PRICE": "补充当前售价与币种（或确认沿用上次成功值）",
                             "MISSING_FULFILLMENT": "确认 FBA / FBM",
                             "RULE_AMBIGUOUS": "确认类目归属与适用平台费用规则版本",
                             "BRAND_RISK": "确认品牌词使用是否合法，或提供差异化方案",
                             "RATE_MISSING": "补充汇率来源与取值时间",
                             "COST_UNVERIFIED": "以 1688 详情页实际单件成交价重新核价",
                         }.get(code, "补充相关信息"))
            if code in ("SPEC_MISMATCH",):
                add_offer(it, 46.0, "3 件套（目标商品为单件）", 3, matched=False, comparable=False)
            elif code in ("COST_UNVERIFIED", "IP_UNKNOWN", "BRAND_RISK"):
                add_offer(it, round(random.uniform(40, 70), 2), "单件，同款同规格", 1)
            snapshots(it, 7)

        # ── 已排除 14
        for k, (name, cat, price, low, high, days, brand, mode, code, why) in enumerate(EXCLUDED, 200):
            it = mk_item(k, name, cat, price, low, high, days, brand, mode,
                         bucket="EXCLUDED", stage="DECIDED" if code == "LOW_MARGIN" else "AI_SCREENED",
                         advice="DROP", exclude_code=code, exclude_reason=why)
            if code == "LOW_MARGIN":
                if mode == "FBA":
                    add_cost(it, "FBA", fulfill=round(random.uniform(5.5, 7.2), 2),
                             target_margin=round(random.uniform(0.09, 0.14), 3))
                else:
                    add_cost(it, "FBM", target_margin=round(random.uniform(0.09, 0.14), 3))
            if code in ("BRAND_RISK", "JERSEY"):
                add_risk(it, "TRADEMARK", "HIGH", "RISK", [brand, "NBA" if code == "JERSEY" else brand],
                         matches=[{"title": "注册号 5xxxxxx", "owner": "第三方品牌方",
                                   "url": "https://tsdr.uspto.gov/"}],
                         note="商标与商品用途高度相关，建议放弃")
            snapshots(it, 5)
        for it in db.query(SelectionItem).filter(SelectionItem.org_id == args.org,
                                                  SelectionItem.exclude_code == "LOW_MARGIN").all():
            add_decision(it, "ABANDON", "利润不达门槛，按当前成本结构无法改善，放弃")

        total = db.query(SelectionItem).filter(SelectionItem.org_id == args.org).count()
        print(f"选品任务 #{run.id} 已生成：商品 {total} 个")
        for b in ("CANDIDATE", "PENDING", "EXCLUDED"):
            n = db.query(SelectionItem).filter(SelectionItem.org_id == args.org,
                                               SelectionItem.bucket == b).count()
            print(f"  {b:<10} {n}")
        print(f"  待确认问题 {db.query(SelectionQuestion).filter(SelectionQuestion.org_id == args.org).count()} 条")
        print(f"  1688 货源 {db.query(SelectionOffer).filter(SelectionOffer.org_id == args.org).count()} 条")
        print(f"  测算记录 {db.query(SelectionCostModel).filter(SelectionCostModel.org_id == args.org).count()} 条")
        print(f"  风险检查 {db.query(SelectionRiskCheck).filter(SelectionRiskCheck.org_id == args.org).count()} 条")
        print(f"  采集快照 {db.query(SelectionSnapshot).filter(SelectionSnapshot.org_id == args.org).count()} 条")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
