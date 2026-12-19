"""
选品数据导入（CSV / XLSX 异步导入与去重覆盖）的测试。

关键约束：
* 缺必需列 → 明确报错，不静默导入空数据；
* 空值字段（毛利等）保持 ``None``，**不当作 0**；
* 同一「档案 + 周起始日」重复导入 → **覆盖**，不累加；
* 有错误的行被跳过并报告，不写入半截数据；
* 跨组织不可见。
"""
import io

import pytest

from app.agents.product_selection import import_service as IMP
from app.infrastructure.database.session import SessionLocal
from app.models.selection import ProductResearchProfile, ProductResearchSource, ProductWeeklyFact

ORG = 1
OTHER_ORG = 999


@pytest.fixture()
def db_session():
    with SessionLocal() as db:
        yield db


@pytest.fixture()
def profile(db_session):
    row = ProductResearchProfile(org_id=ORG, name="导入测试档案", category="家居",
                                  target_platform="AMAZON_US", data_source="IMPORT")
    db_session.add(row)
    db_session.commit()
    db_session.refresh(row)
    yield row
    db_session.query(ProductWeeklyFact).filter(
        ProductWeeklyFact.profile_id == row.id).delete()
    db_session.query(ProductResearchSource).filter(
        ProductResearchSource.profile_id == row.id).delete()
    db_session.delete(row)
    db_session.commit()


def _csv(rows: str) -> bytes:
    return rows.encode("utf-8-sig")


HEADER = "商品键,商品名,周起始日,销量,销售额,毛利,竞争指数,趋势分,币种\n"


def test_parse_rejects_unsupported_extension(db_session, profile):
    """只支持 CSV / XLSX。"""
    with pytest.raises(IMP.SelectionImportError):
        IMP.parse_selection_file("data.txt", b"a,b")


def test_map_columns_by_alias():
    """列名别名能映射到内部字段。"""
    mapping = IMP.map_columns(["商品键", "销量", "unknown_column"])
    assert mapping["product_key"] == "商品键"
    assert mapping["net_sales_qty"] == "销量"
    assert "unknown_column" not in mapping.values()


def test_normalize_keeps_unknown_numeric_as_none():
    """空数值 → None（未知），不当作 0。"""
    normalized, errors = IMP.normalize_row(
        {"商品键": "A1", "周起始日": "2026-01-05", "毛利": "", "竞争指数": None},
        {"product_key": "商品键", "week_start": "周起始日",
         "gross_profit": "毛利", "competition_index": "竞争指数"})
    assert not errors
    assert normalized["gross_profit"] is None
    assert normalized["competition_index"] is None


def test_normalize_reports_bad_number():
    """非数字要报错，不是静默变成 0。"""
    normalized, errors = IMP.normalize_row(
        {"商品键": "A1", "周起始日": "2026-01-05", "毛利": "abc"},
        {"product_key": "商品键", "week_start": "周起始日", "gross_profit": "毛利"})
    assert errors
    assert normalized["gross_profit"] is None


def test_normalize_requires_key_and_week():
    """缺必填字段 → 报错。"""
    _, errors = IMP.normalize_row({"商品名": "x"},
                                  {"product_key": "商品键", "week_start": "周起始日"})
    joined = " ".join(errors)
    assert "product_key" in joined
    assert "week_start" in joined


def test_week_start_groups_to_monday():
    """周维度汇总按自然周（周一）归并。"""
    from datetime import date
    assert IMP.week_start_of(date(2026, 1, 8)) == date(2026, 1, 5)   # 周四 → 周一
    assert IMP.week_start_of(date(2026, 1, 5)) == date(2026, 1, 5)   # 周一 → 自身


def test_import_requires_required_columns(db_session, profile):
    """缺少必需列 → 明确报错。"""
    with pytest.raises(IMP.SelectionImportError) as exc:
        IMP.execute_import(db_session, ORG, profile.id, "x.csv",
                           _csv("商品名,销量\nA,1\n"))
    assert "product_key" in str(exc.value) or "商品键" in str(exc.value)


def test_import_writes_facts_and_keeps_unknown_profit(db_session, profile):
    """导入写入周事实；毛利缺失时保持 NULL。"""
    raw = _csv(HEADER + "SKU-1,商品一,2026-01-05,10,1000,,0.4,0.5,USD\n")
    out = IMP.execute_import(db_session, ORG, profile.id, "x.csv", raw, 1)
    assert out["imported_rows"] == 1
    assert out["facts_created"] == 1
    fact = db_session.query(ProductWeeklyFact).filter(
        ProductWeeklyFact.profile_id == profile.id).first()
    assert fact.net_sales_qty == 10
    assert float(fact.net_revenue) == 1000.0
    assert fact.gross_profit is None          # 未知 → 空值
    assert fact.data_source == "IMPORT"


def test_reimport_overwrites_same_week(db_session, profile):
    """同一档案 + 周起始日重复导入 → 覆盖，不累加。"""
    raw1 = _csv(HEADER + "SKU-1,商品一,2026-01-05,10,1000,200,0.4,0.5,USD\n")
    raw2 = _csv(HEADER + "SKU-1,商品一,2026-01-05,3,300,60,0.6,0.7,USD\n")
    IMP.execute_import(db_session, ORG, profile.id, "a.csv", raw1, 1)
    out = IMP.execute_import(db_session, ORG, profile.id, "b.csv", raw2, 1)
    assert out["facts_created"] == 0
    assert out["facts_updated"] == 1
    facts = db_session.query(ProductWeeklyFact).filter(
        ProductWeeklyFact.profile_id == profile.id).all()
    assert len(facts) == 1
    assert facts[0].net_sales_qty == 3      # 被覆盖，不是 10+3
    assert float(facts[0].net_revenue) == 300.0


def test_import_merges_same_product_same_week(db_session, profile):
    """同一商品同一周的多行合并（可加总字段求和）。"""
    raw = _csv(HEADER + "SKU-1,商品一,2026-01-05,10,1000,100,0.4,0.5,USD\n"
                       "SKU-1,商品一,2026-01-07,5,500,50,0.4,0.5,USD\n")
    out = IMP.execute_import(db_session, ORG, profile.id, "x.csv", raw, 1)
    assert out["merged_groups"] == 1
    fact = db_session.query(ProductWeeklyFact).filter(
        ProductWeeklyFact.profile_id == profile.id).first()
    assert fact.net_sales_qty == 15
    assert float(fact.net_revenue) == 1500.0


def test_import_skips_bad_rows_and_reports(db_session, profile):
    """坏行被跳过并报告；好行照常导入。"""
    raw = _csv(HEADER + "SKU-1,商品一,2026-01-05,10,1000,100,0.4,0.5,USD\n"
                       "SKU-2,商品二,not-a-date,10,1000,100,0.4,0.5,USD\n")
    out = IMP.execute_import(db_session, ORG, profile.id, "x.csv", raw, 1)
    assert out["imported_rows"] == 1
    assert out["error_rows"] == 1
    assert out["errors"][0]["row_no"] == 3


def test_import_records_source(db_session, profile):
    """每次导入都登记来源记录（可追溯）。"""
    raw = _csv(HEADER + "SKU-1,商品一,2026-01-05,10,1000,100,0.4,0.5,USD\n")
    out = IMP.execute_import(db_session, ORG, profile.id, "trace.csv", raw, 1)
    source = db_session.query(ProductResearchSource).filter(
        ProductResearchSource.id == out["source_id"]).first()
    assert source is not None
    assert source.source_name == "trace.csv"
    assert source.payload["valid"] == 1


def test_import_is_org_scoped(db_session, profile):
    """其他组织看不到该档案，也不能往里写。"""
    with pytest.raises(IMP.SelectionImportError):
        IMP.execute_import(db_session, OTHER_ORG, profile.id, "x.csv",
                           _csv(HEADER + "SKU-1,商品一,2026-01-05,10,1000,,0.4,0.5,USD\n"))


def test_preview_does_not_write(db_session, profile):
    """预检不落库。"""
    raw = _csv(HEADER + "SKU-1,商品一,2026-01-05,10,1000,100,0.4,0.5,USD\n")
    out = IMP.preview_import(db_session, ORG, profile.id, "x.csv", raw)
    assert out["valid_rows"] == 1
    assert out["error_rows"] == 0
    assert db_session.query(ProductWeeklyFact).filter(
        ProductWeeklyFact.profile_id == profile.id).count() == 0


def test_xlsx_import(db_session, profile):
    """XLSX 也能导入。"""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["商品键", "商品名", "周起始日", "销量", "销售额", "毛利", "竞争指数", "趋势分", "币种"])
    ws.append(["SKU-X", "商品X", "2026-02-02", 7, 700, 140, 0.3, 0.8, "USD"])
    buf = io.BytesIO()
    wb.save(buf)
    out = IMP.execute_import(db_session, ORG, profile.id, "x.xlsx", buf.getvalue(), 1)
    assert out["imported_rows"] == 1
    fact = db_session.query(ProductWeeklyFact).filter(
        ProductWeeklyFact.profile_id == profile.id).first()
    assert fact.net_sales_qty == 7


def test_template_is_generated():
    """模板可生成（含填写说明）。"""
    content, filename, media = IMP.build_template("csv")
    assert "商品键".encode("utf-8") in content
    assert filename.endswith(".csv")
    xlsx, filename2, media2 = IMP.build_template("xlsx")
    assert xlsx[:2] == b"PK"


def test_import_api_requires_login(client):
    """未登录不得导入。"""
    r = client.post("/api/v1/product-selection/profiles/1/imports")
    assert r.status_code in (401, 403)
