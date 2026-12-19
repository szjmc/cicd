"""统一重算引擎 —— 单测（测试库，用例自建自清）。

覆盖提示词第十节的硬要求：幂等去重、ACTUAL 必须已审批、FORECAST 不覆盖 ACTUAL、
缺数据不猜、暂停/取消/重试、快照可查。
"""
import pytest

from app.infrastructure.database.session import SessionLocal
from app.models.d1d7 import ProductCostSnapshot, ProductProfitSnapshot
from app.models.env_dynamics import EnvEvent, ParamChangeRequest, RecalcTask
from app.models.selection_pipeline import SelectionCostModel, SelectionItem
from app.services import recalc_engine as R

ORG = 1
USER = 1


def _purge_snapshots(db, item_id: int) -> None:
    """删快照：先利润后成本（外键方向），再提交。"""
    for snap in (ProductProfitSnapshot, ProductCostSnapshot):
        db.query(snap).filter(snap.item_id == item_id).delete()
    db.commit()


@pytest.fixture()
def ctx():
    """建 1 个商品 + 1 条历史测算记录 + 已审批/未审批两个事件，用完清干净。"""
    db = SessionLocal()
    item = SelectionItem(org_id=ORG, market="US", asin="D1D7TEST", title="重算引擎测试商品",
                         category="Home & Kitchen", fulfillment="FBA", currency="USD",
                         price=39.9, contains_test_data=True)
    db.add(item)
    db.commit()
    db.refresh(item)
    model = SelectionCostModel(
        org_id=ORG, item_id=item.id, mode="FBA", selling_price=39.9, price_currency="USD",
        fx_rate=7.2, unit_cost=37.0, first_leg=9.0, last_leg=15.0, fulfillment_fee=5.2,
        storage_share=1.1, ad_reserve=0.0, platform_fee_rate=0.15,
        threshold=0.30, contains_test_data=True,
    )
    db.add(model)
    approved = EnvEvent(org_id=ORG, event_type="TARIFF", object_name="已审批关税事件",
                        claim_type="FACT", credibility=0.9, cross_verified=True,
                        event_state="ACTUAL", event_approval_status="APPROVED",
                        apply_markets=["US"], data_source="TEST", contains_test_data=True)
    pending = EnvEvent(org_id=ORG, event_type="TARIFF", object_name="未审批关税事件",
                       claim_type="FACT", credibility=0.9, cross_verified=True,
                       event_state="ACTUAL", event_approval_status="PENDING_APPROVAL",
                       apply_markets=["US"], data_source="TEST", contains_test_data=True)
    db.add_all([approved, pending])
    db.commit()
    db.refresh(approved)
    db.refresh(pending)
    yield {"db": db, "item": item, "approved": approved, "pending": pending}
    # 清理：快照 → 任务 → 事件 → 测算 → 商品
    db.rollback()
    # 先删利润快照（它引用成本快照），再删成本快照
    for snap in (ProductProfitSnapshot, ProductCostSnapshot):
        db.query(snap).filter(snap.item_id == item.id).delete()
    db.query(RecalcTask).filter(RecalcTask.org_id == ORG,
                                RecalcTask.event_key.like("%D1D7%")).delete()
    for ev in (approved, pending):
        db.query(ParamChangeRequest).filter(ParamChangeRequest.event_id == ev.id).delete()
        db.query(RecalcTask).filter(RecalcTask.trigger_event_id == ev.id).delete()
        try:
            db.delete(db.get(EnvEvent, ev.id))
        except Exception:
            db.rollback()
    db.commit()
    db.query(SelectionCostModel).filter(SelectionCostModel.item_id == item.id).delete()
    db.delete(db.get(SelectionItem, item.id))
    db.commit()
    db.close()


def _trigger(ctx, ev, **kw):
    eng = R.RecalcEngine(ctx["db"], ORG, USER, "tester")
    return eng.trigger(kw.pop("event_type", "TARIFF_CHANGED"), ev.id,
                       affected_product_ids=kw.pop("ids", [ctx["item"].id]),
                       **kw)


def test_invalid_event_type_rejected(ctx):
    with pytest.raises(ValueError):
        _trigger(ctx, ctx["approved"], event_type="NOT_A_TYPE")


def test_actual_requires_approval_else_forecast(ctx):
    out = _trigger(ctx, ctx["pending"], run_async=False)
    assert out["mode"] == "FORECAST"
    assert "未通过审批" in (out["downgrade_note"] or "")
    snaps = (ctx["db"].query(ProductCostSnapshot)
             .filter(ProductCostSnapshot.item_id == ctx["item"].id,
                     ProductCostSnapshot.mode == "FORECAST").all())
    assert len(snaps) == 1 and snaps[0].is_current is True


def test_idempotent_same_event_only_one_task(ctx):
    first = _trigger(ctx, ctx["approved"], run_async=False)
    second = _trigger(ctx, ctx["approved"], run_async=False)
    assert first["idempotency_hit"] is False
    assert second["idempotency_hit"] is True
    assert second["task"].id == first["task"].id
    n = (ctx["db"].query(RecalcTask)
         .filter(RecalcTask.event_key == R.event_key("TARIFF_CHANGED",
                                                     ctx["approved"].id, "ACTUAL")).count())
    assert n == 1


def test_force_creates_new_run_same_key_reused(ctx):
    first = _trigger(ctx, ctx["approved"], run_async=False)
    forced = _trigger(ctx, ctx["approved"], run_async=False, force=True)
    assert forced["idempotency_hit"] is False
    # 幂等键唯一：强制重算复用同一行（不产生第二个 key）
    n = (ctx["db"].query(RecalcTask)
         .filter(RecalcTask.event_key == R.event_key("TARIFF_CHANGED",
                                                     ctx["approved"].id, "ACTUAL")).count())
    assert n == 1
    assert forced["task"].id == first["task"].id


def test_forecast_never_overwrites_actual_snapshot(ctx):
    _trigger(ctx, ctx["approved"], run_async=False)                 # ACTUAL
    _trigger(ctx, ctx["pending"], run_async=False)                  # FORECAST
    costs = (ctx["db"].query(ProductCostSnapshot)
             .filter(ProductCostSnapshot.item_id == ctx["item"].id).all())
    by_mode = {c.mode: c for c in costs}
    assert by_mode["ACTUAL"].is_current is True
    assert by_mode["FORECAST"].is_current is True
    assert by_mode["ACTUAL"].id != by_mode["FORECAST"].id
    # ACTUAL 快照仍是最新一条 ACTUAL，没有被 FORECAST 顶掉
    current_actual = [c for c in costs if c.mode == "ACTUAL" and c.is_current]
    assert len(current_actual) == 1


def test_snapshot_keeps_versions_and_trigger(ctx):
    out = _trigger(ctx, ctx["approved"], run_async=False)
    task = out["task"]
    snap = (ctx["db"].query(ProductCostSnapshot)
            .filter(ProductCostSnapshot.item_id == ctx["item"].id,
                    ProductCostSnapshot.mode == "ACTUAL").first())
    assert snap.recalc_task_id == task.id
    assert snap.trigger_type == "TARIFF_CHANGED"
    assert snap.model_version == R.MODEL_VERSION
    assert snap.total_cost is not None and snap.total_cost > 0
    profit = (ctx["db"].query(ProductProfitSnapshot)
              .filter(ProductProfitSnapshot.cost_snapshot_id == snap.id).first())
    assert profit.net_margin is not None
    assert profit.risk_level in ("LOW", "MEDIUM", "HIGH", "EXTREME")
    assert profit.recommendation


def test_missing_cost_model_is_skipped_not_zero(ctx):
    """没有历史测算记录的商品：不写快照、不填 0，记 skipped 原因。"""
    db = ctx["db"]
    orphan = SelectionItem(org_id=ORG, market="US", asin="D1D7NOCOST", title="无测算记录",
                           category="Home & Kitchen", fulfillment="FBA", currency="USD",
                           contains_test_data=True)
    db.add(orphan)
    db.commit()
    db.refresh(orphan)
    try:
        out = _trigger(ctx, ctx["approved"], ids=[orphan.id], run_async=False)
        assert out["task"].affected_item_count == 0
        assert (db.query(ProductCostSnapshot)
                .filter(ProductCostSnapshot.item_id == orphan.id).count()) == 0
        assert "无历史测算记录" in str(out["task"].scope.get("skipped"))
    finally:
        _purge_snapshots(db, orphan.id)
        db.query(RecalcTask).filter(RecalcTask.trigger_event_id == ctx["approved"].id).delete()
        db.delete(db.get(SelectionItem, orphan.id))
        db.commit()


def test_pause_and_cancel_and_retry(ctx):
    db = ctx["db"]
    eng = R.RecalcEngine(db, ORG, USER, "tester")
    out = eng.trigger("TARIFF_CHANGED", ctx["approved"].id,
                      affected_product_ids=[ctx["item"].id], run_async=False)
    task_id = out["task"].id
    # 已 SUCCESS 的任务不能取消
    with pytest.raises(ValueError):
        eng.cancel(task_id)
    # 造一个 PENDING 任务，验证暂停→恢复→取消
    t2 = RecalcTask(org_id=ORG, trigger_type="EVENT", event_type="TARIFF_CHANGED",
                    event_key=f"TARIFF_CHANGED:{ctx['approved'].id}:PAUSETEST",
                    mode="ACTUAL", status="PENDING", affected_product_ids=[ctx["item"].id],
                    contains_test_data=True, data_source="TEST")
    db.add(t2)
    db.commit()
    db.refresh(t2)
    eng.pause(t2.id, "盘点高峰，先停")
    assert db.get(RecalcTask, t2.id).status == "PAUSED"
    eng.resume(t2.id, "继续")
    db.refresh(t2)
    assert t2.status in ("PENDING", "RUNNING", "SUCCESS")
    t3 = RecalcTask(org_id=ORG, trigger_type="EVENT", event_type="TARIFF_CHANGED",
                    event_key=f"TARIFF_CHANGED:{ctx['approved'].id}:CANCELTEST",
                    mode="ACTUAL", status="PENDING", contains_test_data=True,
                    data_source="TEST")
    db.add(t3)
    db.commit()
    eng.cancel(t3.id, "不用了")
    assert db.get(RecalcTask, t3.id).status == "CANCELLED"
    # 失败任务可重跑
    t3.status = "FAILED"
    db.commit()
    eng.retry(t3.id, "人工重跑")
    assert db.get(RecalcTask, t3.id).status in ("SUCCESS", "FAILED")


def test_snapshots_query_and_list_tasks(ctx):
    eng = R.RecalcEngine(ctx["db"], ORG, USER, "tester")
    eng.trigger("TARIFF_CHANGED", ctx["approved"].id,
                affected_product_ids=[ctx["item"].id], run_async=False)
    snap = eng.snapshots(ctx["item"].id)
    assert snap["counts"]["costs"] >= 1 and snap["counts"]["profits"] >= 1
    tasks, total = eng.list_tasks(event_type="TARIFF_CHANGED")
    assert total >= 1 and all(t.event_type == "TARIFF_CHANGED" for t in tasks)


def test_event_from_other_org_rejected(ctx):
    db = ctx["db"]
    foreign = EnvEvent(org_id=2, event_type="TARIFF", object_name="别的组织的事件",
                       claim_type="FACT", credibility=0.9, cross_verified=True,
                       event_state="ACTUAL", event_approval_status="APPROVED",
                       data_source="TEST", contains_test_data=True)
    db.add(foreign)
    db.commit()
    try:
        out = _trigger(ctx, foreign, run_async=False)
        assert out["mode"] == "FORECAST"   # 不属于本组织 → 不能写 ACTUAL
    finally:
        _purge_snapshots(db, ctx["item"].id)
        db.query(RecalcTask).filter(RecalcTask.trigger_event_id == foreign.id).delete()
        db.query(ParamChangeRequest).filter(ParamChangeRequest.event_id == foreign.id).delete()
        db.delete(foreign)
        db.commit()
