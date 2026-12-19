"""爬虫目标注册表：一个目标 = 一个站点的抓取策略 + 解析器 + 字段映射。

新增平台请照此结构加一项，并在 README 里写明合规结论（robots 是否允许、是否需要授权）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .parsers import amazon, books


@dataclass
class Target:
    name: str
    label: str
    base: str
    list_urls: list[str] = field(default_factory=list)
    detail_urls: list[str] = field(default_factory=list)
    parse_list: Callable[[str, str], list[dict]] | None = None
    parse_detail: Callable[[str, str], dict] | None = None
    currency: str | None = None
    #: 合规结论：说明 robots 情况与推荐路径，写进任务的 last_result 便于审计
    compliance: str = ""
    #: 该站点通常是否可用（不可用时给出替代方案，不硬凑）
    recommended: str = ""


TARGETS: dict[str, Target] = {
    "books": Target(
        name="books", label="books.toscrape.com（公开示例站点，供爬虫练习）",
        base="https://books.toscrape.com",
        list_urls=[f"https://books.toscrape.com/catalogue/page-{i}.html" for i in range(1, 6)],
        parse_list=books.parse_list, parse_detail=books.parse_detail, currency="GBP",
        compliance="robots.txt 返回 404 → 按 RFC 9309 视为允许；站点公开标注「供爬虫练习」",
        recommended="直接实时抓取，用于验证整条采集链路",
    ),
    "amazon": Target(
        name="amazon", label="Amazon 公开商品页（/dp/<ASIN>）",
        base="https://www.amazon.com",
        detail_urls=[
            "https://www.amazon.com/dp/B08N5WRWNW",
            "https://www.amazon.com/dp/B07XJ8C8F5",
        ],
        parse_list=amazon.parse_search, parse_detail=amazon.parse_pdp, currency="USD",
        compliance=("robots.txt 允许 /dp/<ASIN>（仅禁止 e-mail-friend、product-availability 等子路径）；"
                    "但站点有强反爬，自动访问常返回 503/验证码，本工具不绕过"),
        recommended=("① 有 PA-API 或 Keepa 授权时走官方接口（推荐，可拿历史价）；"
                     "② 无授权时用浏览器手动另存商品页，再用 --html-dir 解析；"
                     "③ 若要持续抓当前价，请自备合规出口并遵守站点条款"),
    ),
}


def get(name: str) -> Target:
    if name not in TARGETS:
        raise SystemExit(f"未知目标 {name}；可选：{', '.join(TARGETS)}")
    return TARGETS[name]
