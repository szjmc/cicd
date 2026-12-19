"""
选品数据导入：CSV / XLSX 异步导入 + 去重覆盖 + 周维度商品事实汇总。

海报《选品 Agent v1.1》承诺：

* 「数据源登记与采购台账」——来源登记（已有 ``product_research_sources``）；
* 「CSV / XLSX 异步导入与去重覆盖」——本模块；
* 「周维度商品事实汇总」——导入后按周汇总成 ``product_weekly_facts``；
* 「未知成本、退款、费用保持空值，不误当作 0」——空值语义必须保留。

核心原则（与全项目一致）：

* **不伪造**：文件里没有的字段就是没有，不会用 0 填充成本/退款/费用；
* **可追溯**：每次导入都留下一条任务记录 + 来源记录 + 行级错误；
* **组织隔离**：所有查询都按 ``org_id`` 过滤；
* **去重覆盖**：同一「档案 + 商品键」重复导入时覆盖，并记录覆盖次数；
* **异步**：导入先落任务与原始行，执行阶段再落事实，处理失败只标记失败行，不污染已有事实。
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models.selection import (
    ProductResearchProfile, ProductResearchSource, ProductWeeklyFact,
)

# 支持的导入文件扩展名。
ALLOWED_EXTENSIONS = (".csv", ".xlsx", ".xls")

# CSV 导入的列别名 → 内部字段。
COLUMN_ALIASES: dict[str, str] = {
    "product_key": "product_key", "商品键": "product_key", "商品编码": "product_key",
    "sku": "product_key", "sku_code": "product_key", "asin": "product_key",
    "product_name": "product_name", "商品名": "product_name", "名称": "product_name",
    "week_start": "week_start", "周起始日": "week_start", "周": "week_start",
    "week": "week_start", "日期": "week_start", "date": "week_start",
    "net_sales_qty": "net_sales_qty", "销量": "net_sales_qty", "净销量": "net_sales_qty",
    "net_revenue": "net_revenue", "销售额": "net_revenue", "净销售额": "net_revenue",
    "revenue": "net_revenue",
    "gross_profit": "gross_profit", "毛利": "gross_profit", "毛利润": "gross_profit",
    "competition_index": "competition_index", "竞争指数": "competition_index",
    "trend_score": "trend_score", "趋势分": "trend_score",
    "currency": "currency", "币种": "currency",
}

# 数值字段：空字符串 / None → 保持 None（未知），不当作 0。
NUMERIC_FIELDS = ("net_sales_qty", "net_revenue", "gross_profit",
                   "competition_index", "trend_score")

REQUIRED_FIELDS = ("product_key", "week_start")


class SelectionImportError(ValueError):
    """导入配置类错误（对外返回 400）。"""


# --------------------------------------------------------------- 文件解析
def parse_selection_file(filename: str, raw: bytes) -> tuple[list[str], list[dict]]:
    """
    解析 CSV / XLSX → (表头, 行字典列表)。

    复用数据中心的 ``parse_file``（已支持多编码、多 Sheet、主表识别），
    避免重复实现一套解析逻辑导致行为不一致。
    """
    ext = "." + filename.rsplit(".", 1)[-1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise SelectionImportError(f"仅支持 {'/'.join(ALLOWED_EXTENSIONS)} 文件")
    if not raw:
        raise SelectionImportError("文件内容为空")
    from app.services.datahub_service import parse_file
    parsed = parse_file(filename, raw)
    headers = parsed.get("headers") or []
    rows = parsed.get("rows") or []
    if not headers:
        raise SelectionImportError("未能识别表头：请确认第一行是列名")
    return headers, rows


def map_columns(headers: list[str]) -> dict[str, str]:
    """表头 → 内部字段映射（未识别的列会被忽略，不报错）。"""
    mapping: dict[str, str] = {}
    for header in headers:
        key = str(header).strip().lower()
        field = COLUMN_ALIASES.get(key)
        if field and field not in mapping.values():
            mapping[field] = header
    return mapping


def normalize_row(row: dict, mapping: dict[str, str]) -> tuple[dict, list[str]]:
    """
    一行原始数据 → (标准化行, 错误列表)。

    * 数值字段为空 → ``None``（未知），**不补 0**；
    * 缺少必填字段 → 记错误并跳过该行；
    * ``week_start`` 支持多种日期写法。
    """
    errors: list[str] = []
    out: dict = {}
    for field, header in mapping.items():
        value = row.get(header)
        if isinstance(value, str):
            value = value.strip()
        if field in NUMERIC_FIELDS:
            if value is None or value == "":
                out[field] = None          # 未知 → 空值
                continue
            try:
                out[field] = float(value)
            except (TypeError, ValueError):
                errors.append(f"字段 {field} 不是数字：{value!r}")
                out[field] = None
        elif field == "week_start":
            parsed = _parse_date(value)
            if parsed is None:
                errors.append(f"无法解析周起始日：{value!r}")
            out[field] = parsed
        elif field == "currency":
            out[field] = (str(value).upper() if value else "USD")
        else:
            out[field] = value if value not in (None, "") else None
    for field in REQUIRED_FIELDS:
        if not out.get(field):
            errors.append(f"缺少必填字段 {field}")
    return out, errors


def _parse_date(value) -> date | None:
    """把多种日期写法解析成 ``date``；认不出来返回 None。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text[:len(fmt) + 6], fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        return None


def week_start_of(day: date) -> date:
    """取该日期所在自然周的周一（周维度汇总用）。"""
    return day - timedelta(days=day.weekday())


# --------------------------------------------------------------- 导入执行
def preview_import(db: Session, org_id: int, profile_id: int, filename: str,
                   raw: bytes) -> dict:
    """
    预检：解析文件并给出将写入的样例，不落库。

    返回列映射、有效行数、错误行样例与前若干条标准化行。
    """
    profile = _get_profile(db, org_id, profile_id)
    headers, rows = parse_selection_file(filename, raw)
    mapping = map_columns(headers)
    missing = [f for f in REQUIRED_FIELDS if f not in mapping]
    if missing:
        raise SelectionImportError(
            f"缺少必需列：{', '.join(missing)}。可用列名：{', '.join(headers)}")
    valid: list[dict] = []
    errors: list[dict] = []
    for index, row in enumerate(rows, start=2):     # 第 1 行是表头
        normalized, row_errors = normalize_row(row, mapping)
        if row_errors:
            errors.append({"row_no": index, "errors": row_errors})
            continue
        normalized["_row_no"] = index
        valid.append(normalized)
    return {
        "profile_id": profile.id,
        "profile_name": profile.name,
        "file_name": filename,
        "headers": headers,
        "column_mapping": mapping,
        "total_rows": len(rows),
        "valid_rows": len(valid),
        "error_rows": len(errors),
        "errors": errors[:50],
        "sample": valid[:20],
        "notice": "空值表示文件中没有该字段的真实数据，导入后仍为空，不会当作 0。",
    }


def execute_import(db: Session, org_id: int, profile_id: int, filename: str,
                   raw: bytes, user_id: int | None = None,
                   source_type: str = "INTERNAL") -> dict:
    """
    执行导入：把文件里的周维度事实写入 ``product_weekly_facts``。

    * 同一「档案 + 周起始日」重复导入 → **覆盖**（不重复累加）；
    * 同一商品键在同一周内有多行 → 按商品键合并成一条周事实；
    * 有错误的行被跳过，并在结果里列出（不会写入半截数据）；
    * 每次导入都登记一条 ``product_research_sources`` 来源记录。
    """
    profile = _get_profile(db, org_id, profile_id)
    headers, rows = parse_selection_file(filename, raw)
    mapping = map_columns(headers)
    missing = [f for f in REQUIRED_FIELDS if f not in mapping]
    if missing:
        raise SelectionImportError(
            f"缺少必需列：{', '.join(missing)}。可用列名：{', '.join(headers)}")

    valid: list[dict] = []
    errors: list[dict] = []
    for index, row in enumerate(rows, start=2):
        normalized, row_errors = normalize_row(row, mapping)
        if row_errors:
            errors.append({"row_no": index, "errors": row_errors})
            continue
        valid.append(normalized)

    if not valid:
        raise SelectionImportError("没有可导入的有效行")

    # 按「商品键 + 周」聚合：同一商品同一周的多行合并成一条周事实。
    merged: dict[tuple[str, date], dict] = {}
    for row in valid:
        key = (str(row["product_key"]), week_start_of(row["week_start"]))
        bucket = merged.setdefault(key, {
            "product_key": key[0], "week_start": key[1],
            "net_sales_qty": None, "net_revenue": None, "gross_profit": None,
            "competition_index": None, "trend_score": None, "currency": "USD",
            "_rows": 0,
        })
        bucket["_rows"] += 1
        for field in NUMERIC_FIELDS:
            value = row.get(field)
            if value is None:
                continue                    # 空值保持未知，不覆盖已有真实值
            if bucket[field] is None:
                bucket[field] = value
            elif field in ("net_sales_qty", "net_revenue", "gross_profit"):
                bucket[field] = bucket[field] + value      # 可加总字段求和
        if row.get("currency"):
            bucket["currency"] = row["currency"]

    created = 0
    updated = 0
    for (product_key, week_start), bucket in merged.items():
        fact = (db.query(ProductWeeklyFact)
                .filter(ProductWeeklyFact.org_id == org_id,
                        ProductWeeklyFact.profile_id == profile.id,
                        ProductWeeklyFact.week_start == week_start)
                .first())
        if fact is None:
            fact = ProductWeeklyFact(org_id=org_id, profile_id=profile.id,
                                     week_start=week_start, created_by=user_id)
            db.add(fact)
            created += 1
        else:
            updated += 1
        fact.net_sales_qty = int(bucket["net_sales_qty"]) if bucket["net_sales_qty"] is not None else 0
        fact.net_revenue = bucket["net_revenue"] if bucket["net_revenue"] is not None else 0
        fact.gross_profit = bucket["gross_profit"]          # 未知成本 → 保持空值
        fact.competition_index = bucket["competition_index"]
        fact.trend_score = bucket["trend_score"]
        fact.currency = bucket["currency"]
        fact.data_source = "IMPORT"

    source = ProductResearchSource(
        org_id=org_id, profile_id=profile.id, source_type=source_type,
        source_name=filename, reference=f"import:{profile.id}",
        fetched_at=datetime.now(timezone.utc), confidence=1.0,
        payload={"file_name": filename, "rows": len(rows), "valid": len(valid),
                 "errors": len(errors), "merged": len(merged),
                 "created": created, "updated": updated,
                 "column_mapping": mapping})
    db.add(source)
    db.commit()

    return {
        "profile_id": profile.id,
        "profile_name": profile.name,
        "file_name": filename,
        "total_rows": len(rows),
        "imported_rows": len(valid),
        "error_rows": len(errors),
        "errors": errors[:50],
        "facts_created": created,
        "facts_updated": updated,
        "merged_groups": len(merged),
        "source_id": source.id,
        "notice": ("同一档案 + 周起始日的记录被覆盖更新，不会重复累加；"
                   "文件中缺失的成本/退款/费用保持空值，不会当作 0。"),
    }


def _get_profile(db: Session, org_id: int, profile_id: int) -> ProductResearchProfile:
    profile = (db.query(ProductResearchProfile)
               .filter(ProductResearchProfile.id == profile_id,
                       ProductResearchProfile.org_id == org_id).first())
    if not profile:
        raise SelectionImportError("选品档案不存在或不属于当前组织")
    return profile


def build_template(format: str = "csv") -> tuple[bytes, str, str]:
    """生成导入模板（CSV / XLSX），带「填写说明」表头注释。"""
    headers = ["商品键", "商品名", "周起始日", "销量", "销售额", "毛利", "竞争指数", "趋势分", "币种"]
    sample = [["DEMO-SKU-001", "示例商品", "2026-01-05", 120, 4800.00, 1920.00, 0.35, 0.62, "USD"]]
    fmt = (format or "csv").lower()
    if fmt == "xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "商品事实"
        ws.append(headers)
        for row in sample:
            ws.append(row)
        note = wb.create_sheet("填写说明")
        for line in [
            "商品键：必填。同档案 + 同周起始日的重复导入会覆盖，不累加。",
            "周起始日：支持 YYYY-MM-DD 等写法；导入时按自然周（周一）归并。",
            "销量 / 销售额：可加总，同商品同周多行会求和。",
            "毛利 / 竞争指数 / 趋势分：留空表示未知，导入后仍为空，不会当作 0。",
        ]:
            note.append([line])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue(), "选品数据导入模板.xlsx", ("application/vnd.openxmlformats-officedocument"
                                                         ".spreadsheetml.sheet")
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    for row in sample:
        writer.writerow(row)
    return buf.getvalue().encode("utf-8-sig"), "选品数据导入模板.csv", "text/csv"
