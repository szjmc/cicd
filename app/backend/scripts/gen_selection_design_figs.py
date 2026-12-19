#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成《选品 Agent 概要设计》用的架构图（纯 matplotlib 绘制，不依赖外部服务）。

输出目录：docs/attachments/

用法：
    cd backend && python3 scripts/gen_selection_design_figs.py
    # 指定字体：CJK_FONT="Noto Sans CJK SC" python3 scripts/gen_selection_design_figs.py
"""
from __future__ import annotations

import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(os.path.dirname(ROOT), "docs", "attachments", )

# ---------------------------------------------------------------- 字体
PREFERRED = [os.environ.get("CJK_FONT", ""), "Noto Sans CJK SC", "Noto Sans CJK JP",
             "WenQuanYi Zen Hei", "Source Han Sans SC", "Noto Serif CJK SC"]
AVAILABLE = {f.name for f in fm.fontManager.ttflist}
FONT = next((n for n in PREFERRED if n and n in AVAILABLE), None)
if FONT:
    plt.rcParams["font.sans-serif"] = [FONT]
plt.rcParams["axes.unicode_minus"] = False

INK = "#1F3252"
BLUE = "#3B74D1"
LIGHT = "#FFFFFF"
GREY = "#8A93A5"
WARN = "#C2410C"
OK = "#0F766E"
PURPLE = "#6D4AA6"
SOFT_BLUE = "#EAF1FB"
SOFT_GREEN = "#F0F7F4"
SOFT_WARN = "#FFF7ED"
SOFT_GREY = "#F5F5F7"
HEAD = "#DFE7F4"


def canvas(w, h, title, subtitle):
    fig, ax = plt.subplots(figsize=(w, h))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    ax.add_patch(plt.Rectangle((0, 0), 100, 100, color="white", zorder=0))
    ax.text(2.5, 97, title, fontsize=17, fontweight="bold", color=INK, va="top")
    ax.text(2.5, 92.5, subtitle, fontsize=9.6, color=GREY, va="top")
    return fig, ax


def section(ax, x, y, w, h, label, fc="#F7F9FD", ec="#D7DFEE", head_fc=HEAD):
    """带标题条的分区；返回内容区 (x, y, w, h)。"""
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.25,rounding_size=1.4",
                                linewidth=1.0, edgecolor=ec, facecolor=fc, zorder=1))
    strip_h = 3.0 if h > 12 else 2.6
    ax.add_patch(FancyBboxPatch((x, y + h - strip_h), w, strip_h,
                                boxstyle="round,pad=0.25,rounding_size=1.0",
                                linewidth=0, facecolor=head_fc, zorder=2))
    ax.text(x + 1.3, y + h - strip_h / 2, label, fontsize=9.2, color="#48608C",
            fontweight="bold", va="center", ha="left", zorder=3)
    return x, y + 0.8, w, h - strip_h - 1.0


def card(ax, x, y, w, h, title, lines=(), fc=LIGHT, ec=BLUE, tc=None, title_fs=10.2,
         line_fs=8.2, lw=1.35, bold_title=True):
    """带标题 + 若干说明行的卡片；文本整体垂直居中，不会溢出。"""
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.3,rounding_size=1.1",
                                linewidth=lw, edgecolor=ec, facecolor=fc, zorder=3))
    n = len(lines)
    total = 3.0 + n * 2.55
    top = y + h / 2 + total / 2
    ax.text(x + w / 2, top - 1.5, title, ha="center", va="center", fontsize=title_fs,
            color=tc or INK, fontweight="bold" if bold_title else "normal", zorder=4)
    for i, line in enumerate(lines):
        ax.text(x + w / 2, top - 3.6 - i * 2.55, line, ha="center", va="center",
                fontsize=line_fs, color=GREY, zorder=4)


def note(ax, x, y, w, h, title, body, ec=INK, fc=SOFT_BLUE, title_fs=10.4, body_fs=8.4,
         align="left"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.3,rounding_size=1.2",
                                linewidth=1.3, edgecolor=ec, facecolor=fc, zorder=3))
    body_lines = body.split("\n")
    if align == "center":
        ax.text(x + w / 2, y + h - 2.6, title, ha="center", va="center", fontsize=title_fs,
                color=ec if ec != INK else INK, fontweight="bold", zorder=4)
        for i, line in enumerate(body_lines):
            ax.text(x + w / 2, y + h - 5.6 - i * 2.5, line, ha="center", va="center",
                    fontsize=body_fs, color=GREY, zorder=4)
    else:
        ax.text(x + 1.5, y + h - 2.6, title, ha="left", va="center", fontsize=title_fs,
                color=ec, fontweight="bold", zorder=4)
        for i, line in enumerate(body_lines):
            ax.text(x + 1.5, y + h - 5.8 - i * 2.5, line, ha="left", va="center",
                    fontsize=body_fs, color="#4B5563", zorder=4)


def arrow(ax, xy1, xy2, label="", color=BLUE, lw=1.3, rad=0.0, fs=8, ls="-", dx=0, dy=0,
          zorder=5):
    ax.add_patch(FancyArrowPatch(xy1, xy2, arrowstyle="-|>", color=color, lw=lw,
                                 connectionstyle=f"arc3,rad={rad}", linestyle=ls,
                                 mutation_scale=12, zorder=zorder, shrinkA=1, shrinkB=1))
    if label:
        ax.text((xy1[0] + xy2[0]) / 2 + dx, (xy1[1] + xy2[1]) / 2 + dy, label, fontsize=fs,
                color=color, ha="center", va="center", zorder=zorder + 1,
                bbox=dict(boxstyle="round,pad=0.18", fc="white", ec="none", alpha=0.95))


def save(fig, name):
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    fig.savefig(path, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("saved", path)


# ══════════════════════════════════════════════════ 图 1 分层架构
def fig_architecture():
    fig, ax = canvas(15, 10.2, "图 1　选品 Agent 总体架构（分层）",
                     "规则与金额计算全部确定性；AI 只做文本提取与建议，拿不准就落到“待人工确认”")
    bands = [
        (80.5, 8.6, "接入层", [("Vue3 三页", ["选品分析 / 工作台 / 环境"]),
                            ("REST API", ["FastAPI · 26 选品 + 29 环境端点"]),
                            ("Agent 运行时", ["/agents/{id}/runs 统一入口"]),
                            ("任务中心", ["异步任务池 · 进度可查"])]),
        (64.8, 14.2, "应用编排层（事务边界）", [
            ("SelectionService", ["扫描任务 · 商品库 · 货源核价", "利润测算 · 三区状态机", "决策留痕 · 复查"]),
            ("ProductSelectionAgent", ["研究档案 · 数据源 · 周事实", "加权打分 · 人工评审", "测款决策"]),
            ("EnvAgent / PolicyAgent", ["政策行情文本 → 结构化事件", "六维可信度 · 适用性判定", "变更请求 · 参数重算"])]),
        (49.8, 13.4, "确定性算法层（纯函数，可单测）", [
            ("pricing.compute_cost", ["FBM / FBA 分项成本", "缺项即不给结论"]),
            ("calculators", ["利润与打分", "成本未知不编利润"]),
            ("strategy", ["四情景模拟", "蒙特卡洛 · 保本价反解"]),
            ("env / policy 规则集", ["阈值分级", "证据缺口检查"])]),
        (35.0, 13.2, "AI 与基础能力（缺配置必须显式报未配置）", [
            ("LLM 适配器", ["MOCK / OpenAI 兼容", "is_mock 如实上报"]),
            ("RAG 知识库", ["切片入库 + 检索", "向量库可降级"]),
            ("汇率服务 D7", ["行情拉取 + 人工复核", "影响预览"]),
            ("对象存储 / 导出", ["证据附件", "哈希可回验"])]),
        (17.2, 16.2, "数据层（按表归属分库，禁止跨库 JOIN）", [
            ("MySQL 业务主库", ["107 表：选品 14 张", "经营环境 / D1–D7 配置与留痕", "事务型强一致 · DECIMAL 金额"]),
            ("PostgreSQL 分析库", ["19 对象：销量宽表 / 预测", "只读聚合", "供评分与测算取数"]),
            ("Redis / MinIO / Milvus", ["缓存（可降级为内存）", "证据对象与导出", "向量（profile 可选）"])]),
    ]
    for y, h, label, cards in bands:
        cx, cy, cw, ch = section(ax, 2.5, y, 95, h, label)
        n = len(cards)
        gap = 1.4
        w = (cw - 1.6 - gap * (n - 1)) / n
        for i, (t, lines) in enumerate(cards):
            card(ax, cx + 0.8 + i * (w + gap), cy + 0.6, w, ch - 1.2, t, lines,
                 title_fs=10.0 if n > 3 else 10.6,
                 ec=OK if "算法" in label else (BLUE if "数据" not in label else PURPLE),
                 fc=SOFT_GREEN if "算法" in label else LIGHT)

    arrow(ax, (50, 80.4), (50, 79.2), lw=1.2)
    arrow(ax, (50, 64.7), (50, 63.4), lw=1.1, color=GREY)
    arrow(ax, (50, 49.7), (50, 48.4), lw=1.1, color=GREY)
    arrow(ax, (50, 34.9), (50, 33.6), lw=1.1, color=GREY)

    note(ax, 2.5, 3.0, 95, 12.4,
         "跨层约束（任何一层都不得违反）",
         "· 金额一律定点数（MySQL DECIMAL / PG NUMERIC）；计算入口统一 float()，序列化走 json_codec\n"
         "· 缺数据、没配置、依赖未装，都必须变成显式状态：PENDING / NOT_CONFIGURED / MODEL_UNAVAILABLE\n"
         "· 不允许用默认值把“不知道”包装成“看起来正常的结论”——这是选品 Agent 的第一条红线",
         ec=WARN, fc=SOFT_WARN, title_fs=11)
    save(fig, "选品Agent-图1-总体架构.png")


# ══════════════════════════════════════════════════ 图 2 模块划分
def fig_modules():
    fig, ax = canvas(15, 9.4, "图 2　模块划分、职责边界与测试载体",
                     "算法层纯函数、服务层管事务与状态机、API 层只管契约：每一层都能单独验证")
    rows = [
        ("M1 接入", "api/v1/product_selection.py · env_dynamics.py",
         "26 + 29 个端点 · 鉴权 · 参数校验 · 双库归属", "smoke_test · verify_selection", BLUE),
        ("M2 任务编排", "SelectionService.create_run / list_items / workspace",
         "扫描任务 · 商品库 · 漏斗计数 · 每日快照", "verify_selection（32 项）", BLUE),
        ("M3 归档与评分", "agents/product_selection/service.py + calculators.py",
         "研究档案 · 数据源 · 周事实 · 加权打分 · 评审留痕", "pytest test_selection_pricing", PURPLE),
        ("M4 货源与核价", "SelectionService.add_offer / select_offer",
         "多货源比价 · 规格一致性 · “未核实价”显式标记", "verify_selection · UI 核价页", PURPLE),
        ("M5 利润测算", "pricing.compute_cost + SelectionCostModel",
         "FBM / FBA 分项 · 缺项提问 · 利润率与达标判定", "pytest 11 项 · UI 测算抽屉", OK),
        ("M6 风险检索", "SelectionService.add_risk_check",
         "商标 / 专利 / 合规检索记录与证据 · 线索级 vs 结论级", "verify_selection · UI 风险卡", OK),
        ("M7 三区状态机", "_refresh_state / decide / recheck",
         "CANDIDATE / PENDING / EXCLUDED · 迁移必留理由", "verify_selection · pytest", WARN),
        ("M8 环境与政策", "EnvAgent · PolicyAgent · EnvCenter.vue",
         "文本→事件 · 六维可信度 · 适用性 · 变更请求 · 重算", "verify_env_dynamics（32 项）", "#B45309"),
    ]
    y, h, step = 79.5, 8.4, 9.1
    for name, where, desc, test, color in rows:
        ax.add_patch(FancyBboxPatch((2.5, y), 19.5, h - 1.0, boxstyle="round,pad=0.28,rounding_size=1.1",
                                    linewidth=1.45, edgecolor=color, facecolor=LIGHT, zorder=3))
        ax.text(12.25, y + (h - 1.0) / 2, name, ha="center", va="center", fontsize=10.2,
                color=color, fontweight="bold", zorder=4)
        ax.text(24.0, y + 5.35, where, fontsize=8.2, color=INK, va="center", zorder=4)
        ax.text(24.0, y + 2.05, desc, fontsize=7.9, color=GREY, va="center", zorder=4)
        ax.add_patch(FancyBboxPatch((61.5, y + 0.7), 36.0, h - 2.4,
                                    boxstyle="round,pad=0.2,rounding_size=0.9",
                                    linewidth=0.9, edgecolor="#D7DFEE", facecolor=SOFT_GREY, zorder=3))
        ax.text(79.5, y + (h - 1.0) / 2, test, ha="center", va="center", fontsize=8.0,
                color="#5A6B88", zorder=4)
        y -= step

    note(ax, 2.5, 3.0, 95, 10.6, "共享约束（跨模块不可绕过）",
         "金额 Decimal 存取 · 计算前统一 float() · 状态迁移只能经 Service · 所有拒绝返回业务码而不是 500",
         ec=INK, fc=SOFT_BLUE, align="center", title_fs=10.2, body_fs=8.5)
    save(fig, "选品Agent-图2-模块划分.png")


# ══════════════════════════════════════════════════ 图 3 主流程
def fig_flow():
    fig, ax = canvas(15.4, 8.4, "图 3　选品主流程（八阶段流水线 + 三区状态机）",
                     "每一跳都可能触发“待确认”；系统只回答“缺什么、补什么”，不替人拍板")
    stages = [("采集", "CRAWLED"), ("筛选", "FILTERED"), ("AI 初筛", "AI_SCREENED"),
              ("找货源", "SOURCING"), ("利润测算", "PROFIT"), ("风险检索", "RISK"),
              ("人工评审", "REVIEW"), ("决策", "DECIDED")]
    x0, y0, w, gap, h = 3.0, 71.0, 10.2, 1.3, 9.0
    centers = []
    for i, (top, bottom) in enumerate(stages):
        x = x0 + i * (w + gap)
        centers.append(x + w / 2)
        color = BLUE if i < 5 else (WARN if i < 7 else OK)
        fc = SOFT_BLUE if i < 5 else (SOFT_WARN if i < 7 else SOFT_GREEN)
        ax.add_patch(FancyBboxPatch((x, y0), w, h, boxstyle="round,pad=0.3,rounding_size=1.0",
                                    linewidth=1.35, edgecolor=color, facecolor=fc, zorder=3))
        ax.text(x + w / 2, y0 + h * 0.63, top, ha="center", va="center", fontsize=9.4,
                color=INK, fontweight="bold", zorder=4)
        ax.text(x + w / 2, y0 + h * 0.27, bottom, ha="center", va="center", fontsize=6.9,
                color=GREY, zorder=4)
        if i:
            arrow(ax, (centers[i - 1] + w / 2 - 0.3, y0 + h / 2), (x - 0.3, y0 + h / 2), lw=1.1)

    # 三区
    zones = [
        (3.0, 52.0, 36.0, "PENDING　待确认",
         ["12 类提问码：售价 / 上架时间 / 发货模式 /", "规格不符 / 拿货价未核实 / 费用档位 /",
          "广告计划 / 大件判定 / 汇率 / 商标专利"], WARN, SOFT_WARN),
        (43.0, 52.0, 25.0, "CANDIDATE　候选",
         ["证据齐 + 利润率达门槛 +", "风险仅线索级 → 可测款"], OK, SOFT_GREEN),
        (71.0, 52.0, 26.0, "EXCLUDED　已排除",
         ["排除原因与证据保留", "可复查、可复议"], GREY, SOFT_GREY),
    ]
    for x, y, ww, title, lines, color, fc in zones:
        ax.add_patch(FancyBboxPatch((x, y), ww, 13.0, boxstyle="round,pad=0.3,rounding_size=1.1",
                                    linewidth=1.45, edgecolor=color, facecolor=fc, zorder=3))
        ax.text(x + ww / 2, y + 9.9, title, ha="center", va="center", fontsize=10.4,
                color=color, fontweight="bold", zorder=4)
        for i, line in enumerate(lines):
            ax.text(x + ww / 2, y + 6.1 - i * 2.4, line, ha="center", va="center",
                    fontsize=7.6, color="#4B5563", zorder=4)

    note(ax, 3.0, 34.0, 45.0, 13.0, "selection_questions（逐条闭环）",
         "OPEN → ANSWERED / WAIVED\n答复后重新走利润与风险校验，再落回三区\n答不出来也能“搁置”，但不会被静默丢弃",
         ec=WARN, fc=LIGHT, title_fs=9.8)
    note(ax, 51.5, 34.0, 45.5, 13.0, "selection_decisions（不可篡改留痕）",
         "决策人 · 时间 · 结论 · 理由 · 当时的成本模型版本\n规则或价格变动只触发新一次复查（recheck）\n历史结论保留，不推翻、不改写",
         ec=OK, fc=LIGHT, title_fs=9.8)

    note(ax, 3.0, 17.5, 45.0, 13.0, "成本模型版本化：selection_cost_models",
         "每次测算追加一行（汇率、规则版本、缺项列表）\n利润结论永远可追溯到“当时用的是哪套输入”\n成本卡缺失 → COST_CARD_REQUIRED，不猜成本",
         ec=BLUE, fc="#F8FAFF", title_fs=9.8)
    note(ax, 51.5, 17.5, 45.5, 13.0, "快照与去重：selection_snapshots",
         "采集快照按“商品 + 日期”去重，避免重复抓取放大样本\n同一条流水线可重跑，结果幂等\n快照是复查时唯一的客观依据",
         ec=BLUE, fc="#F8FAFF", title_fs=9.8)

    # 流程 → 三区；三区之间
    arrow(ax, (centers[4], y0 - 0.2), (20.5, 65.2), color=WARN, rad=-0.12, lw=1.3,
          label="缺项 / 不确定", dx=-7, dy=1.6)
    arrow(ax, (centers[5], y0 - 0.2), (53.5, 65.2), color=GREY, rad=0.10, lw=1.1,
          label="风险线索级", dx=6, dy=1.4)
    arrow(ax, (39.3, 57.0), (42.7, 57.0), color=OK, lw=1.3)
    ax.text(41.0, 59.6, "补齐后", fontsize=7.0, color=OK, ha="center")
    arrow(ax, (68.3, 57.0), (70.7, 57.0), color=GREY, lw=1.2)
    ax.text(69.5, 59.6, "排除留证", fontsize=6.8, color=GREY, ha="center")
    arrow(ax, (20.5, 51.8), (20.5, 47.4), color=WARN, lw=1.2)

    bottom = section(ax, 3.0, 2.5, 94.0, 11.5, "验收口径（真实脚本，不是纸面约定）")
    bx, by, bw, bh = bottom
    for i, (t, lines) in enumerate([
            ("接口验收 verify_selection.py", ["32 项：三区状态机 · 缺项提问 · 决策守卫"]),
            ("测算单测 pytest", ["11 项：FBM/FBA 分项 · 缺项不给结论"]),
            ("UI 实拍 probe-workbench.mjs", ["三区入口 · 卡片数 · 缩略图出图数"]),
            ("端到端冒烟 smoke_test.py", ["174/174：选品链路过一遍真实接口"])]):
        card(ax, bx + 0.9 + i * 23.3, by + 0.4, 22.2, bh - 0.8, t, lines, title_fs=8.6, line_fs=7.4,
             ec=OK if i < 3 else BLUE)
    save(fig, "选品Agent-图3-主流程.png")


# ══════════════════════════════════════════════════ 图 4 数据架构
def fig_data():
    fig, ax = canvas(15, 9.2, "图 4　数据架构概要（选品域 14 张表 + 依赖域）",
                     "选品数据全部落 MySQL 业务主库；分析侧（PG）只提供销量与预测，经同步链路单向流入")
    groups = [
        (74.6, 12.6, "流水线主体", [
            ("selection_runs", ["扫描任务 · 漏斗 · 门槛"]),
            ("selection_items", ["商品库 · 三区状态"]),
            ("selection_snapshots", ["每日采集快照"]),
            ("selection_decisions", ["决策留痕（只追加）"])], SOFT_BLUE, BLUE),
        (60.6, 12.6, "测算与证据", [
            ("selection_offers", ["多货源核价 · 是否核实价"]),
            ("selection_cost_models", ["成本版本（汇率/规则/缺项）"]),
            ("selection_risk_checks", ["商标 · 专利 · 合规证据"]),
            ("selection_questions", ["12 类缺项问答闭环"])], SOFT_GREEN, OK),
        (46.6, 12.6, "归档与评分", [
            ("product_research_profiles", ["研究档案"]),
            ("product_research_sources", ["数据来源与可信度"]),
            ("product_weekly_facts", ["周事实（销量/价格）"]),
            ("product_selection_results", ["打分结果 + 缺维度披露"])], "#F8FAFF", PURPLE),
        (30.6, 12.6, "依赖域（只读引用，不建跨库外键）", [
            ("product_skus / suppliers", ["MySQL：成本卡与货源"]),
            ("orders / order_items", ["MySQL：真实动销"]),
            ("sku_daily_sales（PG）", ["销量宽表（同步维护）"]),
            ("forecast_results（PG）", ["预测结果（补货用）"])], SOFT_GREY, GREY),
    ]
    for y, h, label, cards, fc, ec in groups:
        cx, cy, cw, ch = section(ax, 2.5, y, 95, h, label)
        n = len(cards)
        gap = 1.5
        w = (cw - 1.6 - gap * (n - 1)) / n
        for i, (t, lines) in enumerate(cards):
            card(ax, cx + 0.8 + i * (w + gap), cy + 0.6, w, ch - 1.2, t, lines,
                 fc=LIGHT, ec=ec, title_fs=9.8, line_fs=7.8)

    note(ax, 2.5, 7.0, 95, 19.0, "读写边界（这条边界决定了整个异常处理策略）",
         "· 写：选品域全在 MySQL，一个事务里完成“写成本模型 + 迁状态 + 落提问/决策”\n"
         "· 读：分析结论（销量趋势 / 预测）从 PG 读，读到的是“上次同步后的快照”，接口回传数据时间\n"
         "· 一致性：不跨库 JOIN、不跨库事务；跨库只经 Outbox → sync_analytics → 对账（差异必须为 0）\n"
         "· 金额：MySQL DECIMAL(18,2|4|6|8) ↔ PG NUMERIC 同精度，对账用 1 分钱容差兜底浮点换算",
         ec=WARN, fc=SOFT_WARN, title_fs=10.6)
    save(fig, "选品Agent-图4-数据架构.png")


# ══════════════════════════════════════════════════ 图 5 部署架构
def fig_deploy():
    fig, ax = canvas(14.8, 8.6, "图 5　部署架构概要",
                     "双库（MySQL 业务 + PG 分析）是基线；Milvus / ComfyUI / 外部平台按 profile 可选，缺省不启动")
    cx, cy, cw, ch = section(ax, 2.5, 79.5, 95, 9.0, "接入")
    for i, (t, lines) in enumerate([("浏览器（Vue3 SPA）", ["选品分析 / 工作台 / 环境中心"]),
                                    ("Nginx", ["静态资源 + /api 反代"]),
                                    ("外部平台 / 行情 / 政策", ["可选；未配置时 NOT_CONFIGURED"])]):
        card(ax, cx + 0.8 + i * 31.4, cy + 0.5, 30.0, ch - 1.0, t, lines, title_fs=10.2)

    cx, cy, cw, ch = section(ax, 2.5, 57.0, 95, 20.5, "应用层（无状态，可水平扩展）")
    apps = [("uvicorn API :8000 / :8002", ["2 workers · JWT 鉴权 · 双库按表路由", "选品 26 + 环境 29 端点", "健康检查 /health /ready"]),
            ("Outbox Worker", ["消费 order.created 等事件", "写 PG 宽表 · 失败退避 + 死信", "位点断点续传，重启不丢事件"]),
            ("任务中心（线程池）", ["预测 / 批量测算 / 向量入库", "任务状态落 PG，前端轮询进度", "幂等键防重复执行"])]
    for i, (t, lines) in enumerate(apps):
        card(ax, cx + 0.8 + i * 31.4, cy + 0.6, 30.0, ch - 1.2, t, lines, title_fs=10.2)

    cx, cy, cw, ch = section(ax, 2.5, 32.5, 95, 22.5, "数据与基础设施")
    infra = [("MySQL 8 业务主库", ["107 表（选品 14 张）· 240 外键", "金额 DECIMAL · 备份/恢复脚本"]),
             ("PostgreSQL 分析库", ["19 对象（宽表 / 预测）", "只读聚合 · 同步元数据与对账"]),
             ("Redis", ["缓存 / 限流", "不可用时降级为内存"]),
             ("MinIO", ["证据附件 / 导出文件", "可切本地目录（test_stub）"])]
    for i, (t, lines) in enumerate(infra):
        card(ax, cx + 0.8 + i * 23.4, cy + 0.6, 22.2, ch - 1.2, t, lines,
             title_fs=9.8, ec=BLUE if i < 2 else GREY)

    note(ax, 2.5, 17.5, 46, 12.5, "可选组件（profile=milvus 才启动）",
         "Milvus + etcd：向量检索\n不可用时自动降级 local，并置 degraded=true\n此时接口的 production_ready=false",
         ec=GREY, fc=SOFT_GREY, title_fs=9.8)
    note(ax, 51.5, 17.5, 46, 12.5, "容量与运维要点",
         "2C4G 起步；Milvus 另计 1–2 GB\n每日 02:00 对账；对账差异 ≠ 0 返回码 2\n2 GB 单机上跑全量 pytest 前先停 API",
         ec=GREY, fc=SOFT_GREY, title_fs=9.8)

    arrow(ax, (20, 79.4), (20, 77.7), lw=1.1)
    arrow(ax, (50, 79.4), (50, 77.7), lw=1.0, color=GREY, ls="--")
    for x in (20, 50, 78):
        arrow(ax, (x, 56.9), (x, 55.2), lw=1.0, color=GREY)

    note(ax, 2.5, 3.0, 95, 12.0, "部署即验收",
         "起服务后按 4 条命令判定：`validate_deploy.py`（43 PASS / 0 FAIL）· `smoke_test.py`（174/174）· "
         "`verify_split_*`（116 项）· `pytest`（372 passed）",
         ec=OK, fc="#F0FBF6", align="center", title_fs=10.2, body_fs=8.4)
    save(fig, "选品Agent-图5-部署架构.png")


# ══════════════════════════════════════════════════ 图 6 异常与容错
def fig_resilience():
    fig, ax = canvas(15, 8.8, "图 6　异常与容错设计（每条都有代码护栏）",
                     "原则：宁可返回“明确不可用 / 待确认”，也不返回一个看起来正常的假结论")

    ax.add_patch(FancyBboxPatch((32, 79.5), 36, 8.4, boxstyle="round,pad=0.3,rounding_size=1.2",
                                linewidth=1.5, edgecolor=BLUE, facecolor=SOFT_BLUE, zorder=3))
    ax.text(50, 85.1, "一次选品请求", ha="center", fontsize=11.6, color=INK,
            fontweight="bold", zorder=4)
    ax.text(50, 81.9, "API → Service → 算法 → 数据", ha="center", fontsize=8.4, color=GREY, zorder=4)

    items = [
        ("成本/汇率缺失", "缺项拦截 → PENDING", ["compute_cost 返回 missing 列表", "不产出利润率", "落一条待确认提问 + 补什么"], WARN, SOFT_WARN),
        ("样本不足", "拒绝预测", ["不输出“看起来像预测”的数字", "INSUFFICIENT_DATA", "前端如实展示原因"], WARN, SOFT_WARN),
        ("依赖未安装", "显式不可用", ["MODEL_UNAVAILABLE", "DEPENDENCY_MISSING", "不静默换成别的算法"], PURPLE, "#F4F0FA"),
        ("跨库读写", "单库事务 + Outbox", ["无 2PC：先写 MySQL 再发事件", "重试 + 死信 + 对账兜底", "对账差异 ≠ 0 返回码 2"], BLUE, "#F2F6FD"),
        ("重复提交", "幂等", ["幂等键（order-synced:*）", "重复投递不重复消费", "任务重试不产生双份数据"], BLUE, "#F2F6FD"),
        ("外部服务不可达", "降级可见", ["LLM/Milvus/MinIO/Redis 各有标志位", "is_mock / production_ready", "redis_backend=memory"], GREY, SOFT_GREY),
    ]
    xs = [2.5, 35.0, 67.5]
    ys = [57.8, 36.5]
    for i, (title, verdict, lines, color, fc) in enumerate(items):
        x, y = xs[i % 3], ys[i // 3]
        ax.add_patch(FancyBboxPatch((x, y), 30, 19.0, boxstyle="round,pad=0.3,rounding_size=1.2",
                                    linewidth=1.4, edgecolor=color, facecolor=fc, zorder=3))
        ax.text(x + 15, y + 15.9, title, ha="center", va="center", fontsize=10.6,
                color=INK, fontweight="bold", zorder=4)
        ax.text(x + 15, y + 12.4, verdict, ha="center", va="center", fontsize=9.0,
                color=color, fontweight="bold", zorder=4,
                bbox=dict(boxstyle="round,pad=0.22", fc="white", ec=color, lw=0.8))
        for j, line in enumerate(lines):
            ax.text(x + 15, y + 8.4 - j * 2.5, line, ha="center", va="center",
                    fontsize=7.9, color="#4B5563", zorder=4)
        arrow(ax, (50, 79.4), (x + 15, y + 19.2), lw=0.9, color="#C8D3E8", rad=0.05, zorder=2)

    note(ax, 2.5, 19.0, 95, 13.5, "失败之后的可观测性（每一个“没有结论”都要能解释）",
         "任务日志 task_logs · 决策留痕 selection_decisions · 同步对账 sync_reconcile_report · 审计日志 audit_logs\n"
         "任何一次被拒绝的请求都能回答三件事：缺什么、谁改的、什么时候补上的",
         ec=INK, fc=SOFT_BLUE, title_fs=10.6, body_fs=8.6)

    note(ax, 2.5, 3.0, 95, 14.0, "红线：不允许出现“假成功”",
         "· 不允许把 MOCK / 未配置 / 降级 说成生产可用（接口字段必须带 is_mock、production_ready、degraded）\n"
         "· 不允许用默认值补齐缺失成本后给出利润率\n"
         "· 不允许静默切换算法或数据源而不留痕",
         ec=WARN, fc=SOFT_WARN, title_fs=10.6, body_fs=8.6)
    save(fig, "选品Agent-图6-异常与容错.png")


if __name__ == "__main__":
    print("CJK font:", FONT, "->", OUT)
    fig_architecture()
    fig_modules()
    fig_flow()
    fig_data()
    fig_deploy()
    fig_resilience()
