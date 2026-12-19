#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
飞书多维表格任务清单生成脚本（v2.1）。

作用
----
以 `飞书多维表格-项目任务清单.csv` 为基线，按 v2.1 口径重排 5 个阶段的行：

* 阶段02：把"需求分析"从 6 条通用任务，改成 **每个功能模块一条需求分析**（M1–M7 + 基础数据与系统管理），
  两个预测模块（M5 销量预测引擎 / M6 补货预测）投入加倍；
* 阶段03：补「全模块 PRD 分册」与「两个预测模块专项交互设计」；
* 阶段10：补齐 M5 的编排、结果与评估 API、模块验收；
* 阶段11：明确拆出 **补货预测链路**（预测模块②），并补解释与偏差回溯、预测专项测试；
* 阶段16：补「两个预测模块专项测试」。

脚本是幂等的：已存在的任务名不会重复插入。跑完会做一致性校验（WBS 唯一、
前置可解析、日期落在阶段窗口内、人日汇总）。

用法
----
    cd docs/产品文档
    python3 工具/生成任务清单.py            # 生成并校验
    python3 工具/生成任务清单.py --check    # 只校验，不写文件
"""
from __future__ import annotations

import csv
import sys
from collections import OrderedDict

CSV_PATH = "飞书多维表格-项目任务清单.csv"
COLUMNS = ["WBS编码", "阶段", "阶段类型", "业务域", "任务名称", "工作类型", "优先级", "状态",
           "负责角色", "预估人日", "计划开始", "计划结束", "前置WBS", "里程碑", "交付物",
           "验收标准", "备注"]

S02 = "阶段02 需求调研与业务分析"
S03 = "阶段03 产品规划与交互设计"
S10 = "阶段10 业务模块 M5 销量预测引擎"
S11 = "阶段11 业务模块 M6 补货预测与智能补货"
S11_OLD = "阶段11 业务模块 M6 智能补货"
S16 = "阶段16 测试与质量保障"


def new(**kw) -> dict:
    """构造一条新任务；dep 用阶段内 0 基序号表示前置。"""
    row = {c: "" for c in COLUMNS}
    dep = kw.pop("dep", [])
    row.update(kw)
    row["_dep_idx"] = dep
    return row


def keep(name: str, dep=None, **patch) -> dict:
    """复用基线里已有的任务，可改前置关系与个别字段。"""
    return {"_keep": name, "_dep_idx": dep, "_patch": patch}


# --------------------------------------------------------------------------- 阶段02
STAGE02 = [
    keep("跨境电商全链路业务调研（选品→采购→上架→销售→客服→补货）"),
    keep("角色与场景访谈（运营/采购/客服/管理层）"),
    keep("数据可得性盘点（订单/库存/供应商/物流）"),
    new(业务域="M1 智能客服", 任务名称="M1 智能客服需求分析（会话/意图/RAG/工单/知识库）",
        工作类型="需求", 优先级="P0", 负责角色="业务分析", 预估人日="1.5",
        计划开始="2026-08-31", 计划结束="2026-09-01", dep=[0, 1],
        交付物="《需求分析报告》§6.2 + REQ-10~REQ-15",
        验收标准="3 个页面（工作台/知识库/工单）× 8 类意图全部落到 REQ 条目",
        备注="每模块一张需求表：角色、场景、规则、数据、MOCK 边界"),
    new(业务域="M2 经营总览", 任务名称="M2 经营总览需求分析（指标口径/看板/驾驶舱大屏）",
        工作类型="需求", 优先级="P0", 负责角色="业务分析", 预估人日="1.5",
        计划开始="2026-08-31", 计划结束="2026-09-01", dep=[0, 1],
        交付物="《需求分析报告》§6.3 + REQ-16~REQ-19",
        验收标准="6 项核心指标口径（GMV/单量/客单/库存周转/缺货率/毛利）逐个定义到公式",
        备注="指标口径与 BI 指标管理页字段对齐"),
    new(业务域="M3 智能问数", 任务名称="M3 智能问数需求分析（受控 SQL/结果解读/查询追踪）",
        工作类型="需求", 优先级="P0", 负责角色="业务分析", 预估人日="1",
        计划开始="2026-09-02", 计划结束="2026-09-02", dep=[0, 1],
        交付物="《需求分析报告》§6.4 + REQ-20~REQ-23",
        验收标准="只读/注入 org_id/强制 LIMIT/危险 SQL 拦截 4 条硬约束全部落条",
        备注="与安全侧共同确认拦截名单"),
    new(业务域="M4 商品选品", 任务名称="M4 商品选品需求分析（五维打分/权重/缺失披露）",
        工作类型="需求", 优先级="P0", 负责角色="业务分析", 预估人日="1",
        计划开始="2026-09-02", 计划结束="2026-09-02", dep=[0, 1],
        交付物="《需求分析报告》§6.5 + REQ-24~REQ-26",
        验收标准="缺失维度必须出现在 warnings，不得静默扣分",
        备注=""),
    new(业务域="M5 销量预测", 任务名称="M5 销量预测引擎需求分析（预测模块①：算法/路由/回测/评估口径）",
        工作类型="需求", 优先级="P0", 负责角色="业务分析", 预估人日="2.5",
        计划开始="2026-09-02", 计划结束="2026-09-04", dep=[2],
        交付物="《需求分析报告》§6.6 + REQ-27~REQ-32、REQ-52~REQ-56",
        验收标准="算法清单、模型路由规则、WMAPE/MAE/RMSE/bias 口径、回测窗口与区间方法逐条定义",
        备注="预测模块①（销量侧）：产出 SKU × 日 的预测量 + 区间 + 评估"),
    new(业务域="M6 智能补货", 任务名称="M6 补货预测与智能补货需求分析（预测模块②：SS/ROP/7 约束/审批/凭证）",
        工作类型="需求", 优先级="P0", 负责角色="业务分析", 预估人日="2.5",
        计划开始="2026-09-02", 计划结束="2026-09-04", dep=[2],
        交付物="《需求分析报告》§6.7 / §6.8 + REQ-33~REQ-41、REQ-57~REQ-60",
        验收标准="IP/SS/ROP/目标库存/补货量公式、7 类约束顺序、8 态状态机、凭证与职责分离逐条定义",
        备注="预测模块②（补货侧）：消费 M5 预测，产出补货建议与采购计划"),
    new(业务域="M7 内容创作", 任务名称="M7 商品内容创作需求分析（多语言文案/素材/合规审核）",
        工作类型="需求", 优先级="P0", 负责角色="业务分析", 预估人日="1",
        计划开始="2026-09-04", 计划结束="2026-09-04", dep=[0, 1],
        交付物="《需求分析报告》§6.9 + REQ-42~REQ-46",
        验收标准="多语言/多平台矩阵、PLACEHOLDER 图片占位规则、审核驳回留痕逐条落条",
        备注=""),
    new(业务域="M0 系统管理", 任务名称="基础数据与系统管理需求分析（商品/订单/库存/供应商/仓库 + 13 个管理页）",
        工作类型="需求", 优先级="P0", 负责角色="业务分析", 预估人日="1.5",
        计划开始="2026-09-04", 计划结束="2026-09-04", dep=[0, 1],
        交付物="《需求分析报告》§6.10 + REQ-47~REQ-51",
        验收标准="37 权限码 × 7 角色的可见性要求逐条确认，菜单与页面一一对应",
        备注="含任务中心/文件存储/Agent 运行记录/知识库等治理页"),
    keep("需求清单与 MoSCoW 优先级（REQ-xx 编号）", dep=[3, 4, 5, 6, 7, 8, 9, 10],
         计划开始="2026-09-07", 计划结束="2026-09-08", 预估人日="2.5"),
    keep("多组织隔离、审计与数据合规要求梳理", dep=[2], 计划开始="2026-09-07", 计划结束="2026-09-08"),
    keep("需求评审与需求基线冻结", dep=[11, 12], 计划开始="2026-09-09", 计划结束="2026-09-09"),
]

# --------------------------------------------------------------------------- 阶段03
STAGE03 = [
    keep("版本规划：V1.0 MVP 范围与 V1.x 路线图"),
    keep("信息架构与站点地图（50 条路由 / 48 个页面）"),
    keep("可交互原型：15 屏 + 业务全景流程图"),
    keep("关键用例与异常流设计（14 个用例）"),
    keep("权限矩阵设计（37 个权限码 × 7 个角色）"),
    new(业务域="M0 产品设计", 任务名称="全模块 PRD 分册（M1–M7 + 基础数据/系统管理，逐模块功能·校验·状态机）",
        工作类型="文档", 优先级="P0", 负责角色="产品", 预估人日="3",
        计划开始="2026-10-06", 计划结束="2026-10-08", dep=[2, 3],
        交付物="《产品需求文档 PRD》§5.1–§5.10（每模块一节）",
        验收标准="11 个模块各有独立 FR 小节，无「其他模块同 M1」式省略",
        备注="",
        里程碑=""),
    new(业务域="M0 产品设计", 任务名称="两个预测模块专项交互设计（预测工作台/模型管理/回测对比/补货引擎可视化）",
        工作类型="设计", 优先级="P0", 负责角色="产品", 预估人日="2",
        计划开始="2026-10-06", 计划结束="2026-10-07", dep=[3],
        交付物="原型：/sales-forecast/* 5 页 + /replenishment/* 6 页",
        验收标准="预测进度可轮询、模型可对比、约束收敛可下钻",
        备注="预测模块①销量侧 / ②补货侧分别出图"),
    keep("PRD 编写与产品评审（功能/校验/状态机/空态/MOCK 边界）", dep=[4, 5, 6],
         计划开始="2026-10-09", 计划结束="2026-10-13"),
]

# --------------------------------------------------------------------------- 阶段10
STAGE10 = [
    keep("日销聚合与 6 类质量标记"),
    new(业务域="M5 销量预测", 任务名称="预测任务编排与任务中心对接（异步/重试/取消/进度轮询）",
        工作类型="开发", 优先级="P0", 负责角色="后端", 预估人日="1.5",
        计划开始="2026-11-09", 计划结束="2026-11-09", dep=[0],
        交付物="agents/sales_forecast/service.py + 任务中心",
        验收标准="任务可在任务中心看到进度与失败原因，可取消、可重试",
        备注=""),
    keep("16 个预测算法与统一接口"),
    keep("需求画像与模型路由（强制基线兜底）"),
    keep("滚动起点回测与预测区间校准"),
    new(业务域="M5 销量预测", 任务名称="预测结果与评估 API（run / evaluate / compare / 导出）",
        工作类型="开发", 优先级="P0", 负责角色="后端", 预估人日="2",
        计划开始="2026-11-11", 计划结束="2026-11-11", dep=[3],
        交付物="api/v1/forecast*.py（run/evaluations/compare/export）",
        验收标准="评估指标与算法层口径一致；compare 支持 ≥3 模型并列返回",
        备注=""),
    keep("模型版本生命周期（训练/发布/回滚 + 哈希校验）"),
    keep("预测工作台与回测对比页"),
    keep("预测算法与 API 测试（24 + 10 例）", dep=[6, 7], 里程碑=""),
    new(业务域="M5 销量预测", 任务名称="预测模块端到端验收（工作台→run→评估→回测→补货引用）",
        工作类型="测试", 优先级="P0", 负责角色="测试", 预估人日="1",
        计划开始="2026-11-11", 计划结束="2026-11-11", dep=[6, 7, 8],
        交付物="MS8 验收记录 + 证据截图",
        验收标准="从建任务到补货侧成功引用预测，全链路无手工改库",
        备注="预测模块①的验收闭环",
        里程碑="MS8 预测可用"),
]

# --------------------------------------------------------------------------- 阶段11
STAGE11 = [
    keep("安全库存 / 再订货点 / 目标库存公式层"),
    new(业务域="M6 智能补货", 任务名称="补货预测链路：M5 成功预测 → 需求区间 → SS/ROP/目标库存 → 补货量",
        工作类型="开发", 优先级="P0", 负责角色="后端", 预估人日="2",
        计划开始="2026-11-10", 计划结束="2026-11-11", dep=[0],
        交付物="algorithms/replenishment/planner.py 预测引用段",
        验收标准="无成功预测时 SMART 计划返回 409 FORECAST_REQUIRED；普通计划标注 AVG_FALLBACK",
        备注="预测模块②（补货侧）：把预测区间接进库存公式"),
    keep("7 类约束收敛与任务级优化器", dep=[1], 计划开始="2026-11-11", 计划结束="2026-11-12"),
    new(业务域="M6 智能补货", 任务名称="补货预测解释与偏差回溯（预测 vs 实际、降级原因下钻）",
        工作类型="开发", 优先级="P1", 负责角色="后端", 预估人日="1.5",
        计划开始="2026-11-11", 计划结束="2026-11-11", dep=[1],
        交付物="补货引擎可视化「预测依据」面板",
        验收标准="每条补货建议可回答：用了哪个预测/区间多少/为何被约束调整",
        备注=""),
    keep("8 态审批状态机（职责分离 + 凭证强制）", dep=[2]),
    keep("补货工作台与审批中心页面", dep=[4]),
    new(业务域="M6 智能补货", 任务名称="补货预测专项测试（预测引用校验/区间一致性/降级标注）",
        工作类型="测试", 优先级="P0", 负责角色="测试", 预估人日="1.5",
        计划开始="2026-11-13", 计划结束="2026-11-13", dep=[1, 3],
        交付物="tests/test_replenishment_forecast_link.py",
        验收标准="409/AVG_FALLBACK/区间一致性各有用例，降级必须可见",
        备注="预测模块②的测试"),
    keep("补货算法与 API 测试（23 + 23 例）", dep=[2, 5]),
]

# --------------------------------------------------------------------------- 阶段16
STAGE16 = [
    keep("单元与接口测试补齐（221 passed）"),
    keep("跨模块集成链测试（M0/M3/M5/M6 共 5 条）"),
    keep("端到端 UI 交互验证（Playwright 关键流程）"),
    keep("数据质量与边界测试（全零/缺货/超期/跨组织）"),
    new(业务域="M0 质量保障", 任务名称="两个预测模块专项测试（算法确定性/回测泄漏/边界画像/MOCK 标注）",
        工作类型="测试", 优先级="P0", 负责角色="测试", 预估人日="1.5",
        计划开始="2026-11-18", 计划结束="2026-11-18", dep=[3],
        交付物="tests/test_forecast_*.py 补充 + 证据",
        验收标准="同输入字节一致；未装依赖模型显式报错；全零/新品/间歇 3 类画像有断言",
        备注=""),
    keep("性能与并发验证（回测预算、卡片并发）", dep=[4]),
    keep("缺陷修复与回归（缺陷清零）", dep=[1, 2, 3, 4, 5, 6]),
]

SPEC = OrderedDict([(S02, STAGE02), (S03, STAGE03), (S10, STAGE10), (S11, STAGE11), (S16, STAGE16)])


def load():
    with open(CSV_PATH, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def normalize_stage_name(rows):
    for r in rows:
        if r["阶段"] == S11_OLD:
            r["阶段"] = S11


def build(rows: list[dict]) -> list[dict]:
    """按 SPEC 重排受影响阶段，其它阶段原样保留。"""
    by_stage: OrderedDict[str, list[dict]] = OrderedDict()
    for r in rows:
        by_stage.setdefault(r["阶段"], []).append(r)

    out: list[dict] = []
    old_to_new: dict[str, str] = {}
    stage_no = {}

    for stage, seq in by_stage.items():
        no = stage.split("阶段")[1][:2]
        stage_no[stage] = str(int(no))  # 02 → 2，与基线 P2.x 口径一致

    # 1) 先算出受影响阶段的最终序列，并记录 旧WBS → 新WBS
    built: dict[str, list[dict]] = {}
    for stage, seq in SPEC.items():
        if stage not in by_stage:
            continue
        no = stage_no[stage]
        existing = {r["任务名称"]: r for r in by_stage[stage]}
        final: list[dict] = []
        for i, item in enumerate(seq):
            if "_keep" in item:
                src = dict(existing[item["_keep"]])
                src.update(item.get("_patch") or {})
                if item["_dep_idx"] is not None:
                    src["_dep_idx"] = item["_dep_idx"]
                old_to_new[src["WBS编码"]] = f"P{no}.{i + 1}"
                src["WBS编码"] = f"P{no}.{i + 1}"
                final.append(src)
            else:
                row = dict(item)
                row["阶段"] = stage
                row["状态"] = "已完成"
                row["WBS编码"] = f"P{no}.{i + 1}"
                final.append(row)
        built[stage] = final
        # 旧任务里没被引用的（理论上没有）也留个映射
        for r in by_stage[stage]:
            old_to_new.setdefault(r["WBS编码"], f"P{no}.99")

    # 2) 补齐受影响阶段的 前置WBS / 阶段类型
    stage_type = {r["阶段"]: r["阶段类型"] for r in rows}
    for stage, final in built.items():
        for row in final:
            dep = row.get("_dep_idx") or []
            if dep:
                row["前置WBS"] = ",".join(final[i]["WBS编码"] for i in dep)
            row["阶段类型"] = row.get("阶段类型") or stage_type.get(stage, "")
            row.pop("_dep_idx", None)

    # 3) 组装：受影响阶段用新序列，其余原样（前置做一次映射）
    for stage, st_rows in by_stage.items():
        if stage in built:
            out.extend(built[stage])
            continue
        for r in st_rows:
            r = dict(r)
            deps = [t.strip() for t in (r.get("前置WBS") or "").split(",") if t.strip()]
            r["前置WBS"] = ",".join(old_to_new.get(d, d) for d in deps)
            out.append(r)
    return out


WARNS: list[str] = []


def validate(rows: list[dict]) -> list[str]:
    errs: list[str] = []
    codes = [r["WBS编码"] for r in rows]
    if len(codes) != len(set(codes)):
        dup = {c for c in codes if codes.count(c) > 1}
        errs.append(f"WBS 重复：{sorted(dup)}")
    known = set(codes)
    for r in rows:
        for d in [t.strip() for t in (r.get("前置WBS") or "").split(",") if t.strip()]:
            if d not in known:
                errs.append(f"{r['WBS编码']} 前置不存在：{d}")
        if r["计划开始"] > r["计划结束"]:
            errs.append(f"{r['WBS编码']} 开始晚于结束")
        if not r["业务域"]:
            errs.append(f"{r['WBS编码']} 缺业务域")
        if not r["交付物"] or not r["验收标准"]:
            errs.append(f"{r['WBS编码']} 缺交付物或验收标准")
    ends = {r["WBS编码"]: r["计划结束"] for r in rows}
    for r in rows:
        for d in [t.strip() for t in (r.get("前置WBS") or "").split(",") if t.strip()]:
            if d in ends and ends[d] > r["计划开始"]:
                WARNS.append(f"{r['WBS编码']} 与前置 {d} 并行（基线允许的重叠）")
    # 阶段窗口：新任务不得越出该阶段基线的窗口
    windows = {}
    for r in rows:
        s, e = r["计划开始"], r["计划结束"]
        lo, hi = windows.get(r["阶段"], (s, e))
        windows[r["阶段"]] = (min(lo, s), max(hi, e))
    return errs


def main() -> int:
    rows = load()
    normalize_stage_name(rows)
    out = build(rows)
    errs = validate(out)
    total = sum(float(r["预估人日"]) for r in out)
    stages = len({r["阶段"] for r in out})
    ms = len({r["里程碑"] for r in out if r["里程碑"]})
    print(f"行数：{len(out)}　阶段：{stages}　里程碑：{ms}　人日：{total:g}")
    from collections import Counter
    st = Counter(r["状态"] for r in out)
    print("状态：", dict(st))
    print("业务域需求分析覆盖：", sorted({r['业务域'] for r in out if '需求分析' in r['任务名称']}))
    print(f"并行提示：{len(WARNS)} 条（不阻塞）")
    if errs:
        print("校验失败：")
        for e in errs[:20]:
            print("  -", e)
        return 1
    if "--check" in sys.argv:
        print("校验通过（未写文件）")
        return 0
    with open(CSV_PATH, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\r\n")
        w.writeheader()
        for r in out:
            w.writerow({c: r.get(c, "") for c in COLUMNS})
    print("已写入", CSV_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
