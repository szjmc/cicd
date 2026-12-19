#!/usr/bin/env python3
"""按目标宽度等比缩小 el-table 的列宽，避免表格超出卡片后被裁掉。"""
import re
import sys

def scale_block(block: str, target: int, floor: int = 76) -> str:
    cols = list(re.finditer(r'(<el-table-column\b[^>]*?)\b(min-)?width="(\d+)"', block))
    if not cols:
        return block
    total = sum(int(m.group(3)) for m in cols)
    if total <= target:
        return block
    factor = target / total
    out = []
    last = 0
    for m in cols:
        val = int(m.group(3))
        new = max(floor, int(round(val * factor / 5.0) * 5))
        out.append(block[last:m.start()])
        out.append(m.group(1) + (m.group(2) or '') + 'width="%d"' % new)
        last = m.end()
    out.append(block[last:])
    return ''.join(out)

def process(path: str, target: int, floor: int = 76) -> None:
    src = open(path, encoding='utf-8').read()
    res = []
    pos = 0
    changed = 0
    for m in re.finditer(r'<el-table\b.*?</el-table>', src, re.S):
        block = m.group(0)
        new_block = scale_block(block, target, floor)
        if new_block != block:
            changed += 1
        res.append(src[pos:m.start()])
        res.append(new_block)
        pos = m.end()
    res.append(src[pos:])
    open(path, 'w', encoding='utf-8').write(''.join(res))
    print(f"{path}: scaled {changed} table(s) to <= {target}px")

if __name__ == '__main__':
    target = int(sys.argv[1])
    floor = int(sys.argv[2]) if len(sys.argv) > 2 else 76
    for p in sys.argv[3:]:
        process(p, target, floor)
