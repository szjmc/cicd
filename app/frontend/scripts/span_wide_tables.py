#!/usr/bin/env python3
"""把包含宽表的卡片放到栅格整行（避免表格在两栏布局里被挤成半行文字）。"""
import re
import sys

TARGETS = [
    "src/views/cost-control/Credibility.vue",
    "src/views/cost-control/Quotes.vue",
    "src/views/cost-control/Rd.vue",
    "src/views/cost-control/Fx.vue",
    "src/views/content-generation/Reviews.vue",
    "src/views/system/KnowledgeBases.vue",
    "src/views/data-hub/Overview.vue",
    "src/views/product-selection/Index.vue",
]

for path in TARGETS:
    try:
        src = open(path, encoding="utf-8").read()
    except FileNotFoundError:
        print("skip (missing)", path)
        continue
    out = []
    idx = 0
    changed = False
    for m in re.finditer(r"<el-table\b", src):
        start = m.start()
        # 往前找最近的 section 开标签
        sec = None
        for s in re.finditer(r"<section class=\"([^\"]*)\"", src[:start]):
            sec = s
        if sec is None:
            continue
        # 该 section 与表格之间不能再出现新的 section（否则不属于这个 section）
        if re.search(r"</section>", src[sec.start():start]):
            continue
        classes = sec.group(1)
        if "cb-span" in classes:
            continue
        new_classes = classes + " cb-span"
        out.append((sec.start(), sec.end(), f'<section class="{new_classes}"'))
        changed = True
    if not changed:
        print("no change", path)
        continue
    # 从后往前替换，避免偏移错乱
    for s, e, rep in reversed(out):
        src = src[:s] + rep + src[e:]
    open(path, "w", encoding="utf-8").write(src)
    print("spanned", path, len(out), "table(s)")
