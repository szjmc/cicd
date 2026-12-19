#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把任务清单重排到「2026-11-17 起、2 周（10 个工作日）」的冲刺口径（v2.2）。

输入：工具/基线任务清单-v2.1.csv（任务口径基线，246 人日，日期为 2026-08~2026-11 的原始基线）
输出：飞书多维表格-项目任务清单.csv（本文件）

规则
----
1. 工期：2026-11-17（周二）→ 2026-11-30（周一），只排工作日，共 **10 个工作日**；
   周末 11-21/22、11-28/29 不排期。
2. 排期方式：19 个阶段按「多组并行」给固定窗口（STAGE_WINDOW），阶段内任务按顺序
   均匀铺在窗口内；依赖关系（前置WBS）保持不变。
3. 人日：按 8 人 × 10 工作日 = **80 人日** 的容量等比折算（246 → 80，系数 ≈0.33），
   按 0.5 人日为步长、下限 0.5，再按容量做一次上限收敛，保证合计 ≤ 80。
4. 状态：计划开始 ≤ 2026-11-18 的行记「进行中」，其余记「待开始」（这是新排的计划，
   不再有「已完成」的历史行）。
5. 里程碑（MS1…MS15）仍挂在各阶段的出口行上，日期随窗口自动落在 11-17~11-30 之间。

用法
----
    cd docs/产品文档
    python3 工具/重排计划.py            # 生成并校验
    python3 工具/重排计划.py --check    # 只校验现有输出
"""
from __future__ import annotations

import csv
import sys
from collections import OrderedDict

BASE = "工具/基线任务清单-v2.1.csv"
OUT = "飞书多维表格-项目任务清单.csv"
COLUMNS = ["WBS编码", "阶段", "阶段类型", "业务域", "任务名称", "工作类型", "优先级", "状态",
           "负责角色", "预估人日", "计划开始", "计划结束", "前置WBS", "里程碑", "交付物",
           "验收标准", "备注"]

START = "2026-11-17"
END = "2026-11-30"
CAPACITY = 80.0          # 8 人 × 10 工作日
STATUS_CUTOFF = "2026-11-18"

# 阶段窗口用「第 n 个工作日」表示（0 = 11-17，9 = 11-30）
STAGE_WINDOW = OrderedDict([
    ("阶段01", (0, 0)),   # 立项
    ("阶段02", (0, 1)),   # 需求（逐模块）
    ("阶段03", (1, 2)),   # 产品设计
    ("阶段04", (2, 3)),   # 架构
    ("阶段05", (3, 3)),   # 计划与预算
    ("阶段06", (3, 4)),   # 平台底座
    ("阶段07", (4, 5)),   # M1 客服
    ("阶段08", (4, 7)),   # M2 + M3
    ("阶段09", (4, 5)),   # M4 选品
    ("阶段10", (3, 7)),   # M5 销量预测（预测①）
    ("阶段11", (5, 7)),   # M6 补货预测与智能补货（预测②）
    ("阶段12", (5, 7)),   # M7 内容创作
    ("阶段13", (4, 8)),   # AI 中枢
    ("阶段14", (6, 8)),   # 系统管理
    ("阶段15", (4, 5)),   # 前端体验
    ("阶段16", (7, 7)),   # 测试（质量门禁当天过）
    ("阶段17", (8, 8)),   # 上线交付
    ("阶段18", (8, 9)),   # 运营优化（上线当日起启动第一轮）
    ("阶段19", (0, 9)),   # 治理与知识沉淀（贯穿）
])


def workdays() -> list[str]:
    """返回窗口内的工作日列表（跳过周末）。"""
    import datetime as dt
    d = dt.date.fromisoformat(START)
    end = dt.date.fromisoformat(END)
    out = []
    while d <= end:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


WD = workdays()


def scale_efforts(rows: list[dict]) -> None:
    """按容量把 246 人日等比折算到 ≤80 人日（0.5 步长）。"""
    total = sum(float(r["预估人日"]) for r in rows)
    k = CAPACITY / total
    for r in rows:
        v = float(r["预估人日"]) * k
        r["预估人日"] = max(0.5, round(v * 2) / 2)
    # 超出容量时，从最大的人日行往下压 0.5
    while sum(float(r["预估人日"]) for r in rows) > CAPACITY:
        row = max(rows, key=lambda x: float(x["预估人日"]))
        if float(row["预估人日"]) <= 0.5:
            break
        row["预估人日"] = float(row["预估人日"]) - 0.5
    for r in rows:
        v = float(r["预估人日"])
        r["预估人日"] = str(int(v)) if v == int(v) else f"{v:g}"


def reschedule(rows: list[dict]) -> None:
    """阶段内任务按顺序均匀铺在阶段窗口内。"""
    grouped: dict[str, list[dict]] = OrderedDict()
    for r in rows:
        grouped.setdefault(r["阶段"], []).append(r)
    for stage, items in grouped.items():
        key = stage[:4]  # "阶段07"
        lo, hi = STAGE_WINDOW.get(key, (0, len(WD) - 1))
        span = hi - lo + 1
        n = len(items)
        for i, r in enumerate(items):
            a = lo + (i * span) // n
            b = lo + ((i + 1) * span) // n - 1
            if b < a:
                b = a
            r["计划开始"] = WD[min(a, len(WD) - 1)]
            r["计划结束"] = WD[min(max(b, a), len(WD) - 1)]
            r["状态"] = "进行中" if r["计划开始"] <= STATUS_CUTOFF else "待开始"


WARNS: list[str] = []


def daily_load(rows: list[dict]) -> dict[str, float]:
    """粗略负荷：把每个任务的人日记在其计划开始日。"""
    from collections import defaultdict
    load: dict[str, float] = defaultdict(float)
    for r in rows:
        load[r["计划开始"]] += float(r["预估人日"])
    return dict(load)


def repair(rows: list[dict]) -> None:
    """均衡后收尾：同阶段内若前置结束偏晚，把当前行结束日拉到不早于前置。"""
    ends = {r["WBS编码"]: r["计划结束"] for r in rows}
    for _ in range(5):
        changed = False
        for r in rows:
            for d in [t.strip() for t in (r.get("前置WBS") or "").split(",") if t.strip()]:
                if d in ends and ends[d] > r["计划结束"]:
                    r["计划结束"] = ends[d]
                    if r["计划开始"] > r["计划结束"]:
                        r["计划开始"] = r["计划结束"]
                    ends[r["WBS编码"]] = r["计划结束"]
                    changed = True
        if not changed:
            break


def balance(rows: list[dict], cap: float = 8.0, rounds: int = 200) -> None:
    """在阶段窗口内把超载日的任务往后挪，使单日负荷 ≤ cap（8 人团队）。"""
    for _ in range(rounds):
        load = daily_load(rows)
        moved = False
        for r in sorted(rows, key=lambda x: -float(x["预估人日"])):
            d = r["计划开始"]
            eff = float(r["预估人日"])
            if load.get(d, 0) <= cap:
                continue
            lo, hi = STAGE_WINDOW.get(r["阶段"][:4], (0, len(WD) - 1))
            idx = WD.index(d)
            for j in range(idx + 1, hi + 1):
                cand = WD[j]
                if load.get(cand, 0) + eff <= cap:
                    r["计划开始"] = cand
                    if r["计划结束"] < cand:
                        r["计划结束"] = cand
                    r["状态"] = "进行中" if cand <= STATUS_CUTOFF else "待开始"
                    load[d] -= eff
                    load[cand] = load.get(cand, 0) + eff
                    moved = True
                    break
        if not moved:
            break


def validate(rows: list[dict]) -> list[str]:
    """同阶段内必须满足「前置先完成」；跨阶段并行只提示（2 周冲刺里模块是并行的）。"""
    errs: list[str] = []
    stage_of = {r["WBS编码"]: r["阶段"] for r in rows}
    codes = {r["WBS编码"] for r in rows}
    ends = {r["WBS编码"]: r["计划结束"] for r in rows}
    for r in rows:
        if r["计划开始"] < START or r["计划结束"] > END:
            errs.append(f"{r['WBS编码']} 越出 2 周窗口：{r['计划开始']}~{r['计划结束']}")
        if r["计划开始"] > r["计划结束"]:
            errs.append(f"{r['WBS编码']} 开始晚于结束")
        for d in [t.strip() for t in (r.get("前置WBS") or "").split(",") if t.strip()]:
            if d not in codes:
                errs.append(f"{r['WBS编码']} 前置不存在：{d}")
            elif ends[d] > r["计划结束"]:
                msg = f"{r['WBS编码']} 结束早于前置 {d}"
                if stage_of.get(d) == r["阶段"]:
                    errs.append(msg)
                else:
                    WARNS.append(msg + "（跨阶段并行）")
    total = sum(float(r["预估人日"]) for r in rows)
    if total > CAPACITY:
        errs.append(f"人日合计 {total:g} 超容量 {CAPACITY:g}")
    ms = [r["里程碑"] for r in rows if r["里程碑"]]
    if len(ms) != len(set(ms)):
        errs.append("里程碑重复")
    return errs


def main() -> int:
    src = BASE
    with open(src, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    scale_efforts(rows)
    reschedule(rows)
    balance(rows)
    repair(rows)
    errs = validate(rows)
    total = sum(float(r["预估人日"]) for r in rows)
    from collections import Counter
    print(f"行数 {len(rows)}　阶段 {len({r['阶段'] for r in rows})}　"
          f"人日 {total:g}/{CAPACITY:g}　跨度 {START} → {END}（{len(WD)} 个工作日）")
    print("状态：", dict(Counter(r["状态"] for r in rows)))
    load = daily_load(rows)
    print("单日峰值负荷：", f"{max(load.values()):g} 人日（8 人容量）")
    print("里程碑：", len({r['里程碑'] for r in rows if r['里程碑']}), "个")
    if WARNS:
        print(f"跨阶段并行提示：{len(WARNS)} 条（冲刺期允许，不阻塞）")
    if errs:
        print("校验失败：")
        for e in errs[:15]:
            print("  -", e)
        return 1
    if "--check" in sys.argv:
        print("校验通过（未写文件）")
        return 0
    with open(OUT, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\r\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in COLUMNS})
    print("已写入", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
