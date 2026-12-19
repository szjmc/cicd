"""合规抓取基础设施：robots 闸门、限速、抓取状态语义。

设计原则（不要为了「抓得到」而破坏这些约束）：

1. **先读 robots.txt 再抓**：命中 Disallow 直接返回 ``BLOCKED_ROBOTS``，不发请求。
2. **限速**：同一域名最小间隔 + 抖动，默认 2.0s；并发恒为 1（不做站点压力竞争）。
3. **不绕过任何防护**：不换 IP、不模拟登录、不解验证码、不改 UA 伪装浏览器身份；
   遇到 403 / 429 / 503 / 验证码页，如实记为 ``FETCH_FAILED`` / ``BLOCKED_BOT_WALL``。
4. **值状态**：抓到了但字段缺失 → ``MISSING``；页面确实是 0 价 → ``ZERO``；
   抓取失败 → ``FETCH_FAILED``。下游据此区分「没抓到」和「真的是 0」。
"""
from __future__ import annotations

import hashlib
import random
import time
import urllib.robotparser
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import requests

DEFAULT_UA = ("Mozilla/5.0 (compatible; CrossBorderDataHubBot/1.0; "
              "+https://example.com/bot; compliance-contact=ops@example.com)")

#: 被视为「被反爬挡住」的状态码
BOT_WALL_STATUS = {403, 429, 500, 503}


@dataclass
class PageResult:
    url: str
    status: str                     # OK / ROBOTS_DISALLOWED / HTTP_ERROR / BOT_WALL / TIMEOUT
    http_status: int | None = None
    html: str | None = None
    fetched_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    note: str = ""
    value_state: str = "FETCH_FAILED"

    @property
    def ok(self) -> bool:
        return self.status == "OK"


class RobotsGate:
    """按 host 缓存 robots.txt；读不到（4xx）按 RFC 9309 视为允许，5xx 视为禁止。"""

    def __init__(self, user_agent: str = DEFAULT_UA, timeout: int = 15):
        self.user_agent = user_agent
        self.timeout = timeout
        self._cache: dict[str, tuple[urllib.robotparser.RobotFileParser | None, str]] = {}

    def _load(self, base: str) -> tuple[urllib.robotparser.RobotFileParser | None, str]:
        if base in self._cache:
            return self._cache[base]
        rp = urllib.robotparser.RobotFileParser()
        url = base.rstrip("/") + "/robots.txt"
        try:
            resp = requests.get(url, timeout=self.timeout, headers={"User-Agent": self.user_agent})
        except requests.RequestException as exc:
            self._cache[base] = (None, f"robots.txt 不可达（{exc.__class__.__name__}）→ 按禁止处理")
            return self._cache[base]
        if resp.status_code == 200:
            rp.parse(resp.text.splitlines())
            verdict = "robots.txt 已加载"
            self._cache[base] = (rp, verdict)
        elif 400 <= resp.status_code < 500:
            # RFC 9309 §2.3.1.3：4xx 视为「无限制」
            self._cache[base] = (None, f"robots.txt HTTP {resp.status_code} → 按 RFC 9309 视为允许")
        else:
            self._cache[base] = (None, f"robots.txt HTTP {resp.status_code} → 按禁止处理")
            return (None, self._cache[base][1] + "（禁止）")
        return self._cache[base]

    def verdict(self, url: str) -> tuple[bool, str]:
        from urllib.parse import urlsplit
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        rp, note = self._load(base)
        if rp is None:
            allowed = "禁止" not in note
            return allowed, note
        return rp.can_fetch(self.user_agent, url), f"{note}；can_fetch={rp.can_fetch(self.user_agent, url)}"


class RateLimiter:
    def __init__(self, min_interval: float = 2.0, jitter: float = 0.6):
        self.min_interval = min_interval
        self.jitter = jitter
        self._last: dict[str, float] = {}

    def wait(self, url: str) -> None:
        from urllib.parse import urlsplit
        host = urlsplit(url).netloc
        prev = self._last.get(host)
        if prev is not None:
            delay = self.min_interval + random.uniform(0, self.jitter)
            elapsed = time.monotonic() - prev
            if elapsed < delay:
                time.sleep(delay - elapsed)
        self._last[host] = time.monotonic()


class CompliantClient:
    """只做「合规的一次 GET」：robots → 限速 → GET → 判定状态。"""

    def __init__(self, *, min_interval: float = 2.0, timeout: int = 25,
                 user_agent: str = DEFAULT_UA, respect_robots: bool = True):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": user_agent,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
            "Accept-Encoding": "gzip, deflate",
        })
        self.robots = RobotsGate(user_agent)
        self.limiter = RateLimiter(min_interval)
        self.timeout = timeout
        self.respect_robots = respect_robots

    def get(self, url: str) -> PageResult:
        if self.respect_robots:
            allowed, why = self.robots.verdict(url)
            if not allowed:
                return PageResult(url=url, status="ROBOTS_DISALLOWED",
                                  note=f"robots.txt 不允许抓取：{why}",
                                  value_state="BLOCKED")
        self.limiter.wait(url)
        try:
            resp = self.session.get(url, timeout=self.timeout)
        except requests.Timeout:
            return PageResult(url=url, status="TIMEOUT", note="请求超时", value_state="FETCH_FAILED")
        except requests.RequestException as exc:
            return PageResult(url=url, status="HTTP_ERROR", note=f"{exc.__class__.__name__}: {exc}",
                              value_state="FETCH_FAILED")
        body = resp.text or ""
        low = body.lower()
        walled = any(k in low for k in ("enter the characters you see below",
                                        "type the characters you see",
                                        "/errors/validatecaptcha",
                                        "robot check",
                                        "api-services-support@amazon.com"))
        if resp.status_code in BOT_WALL_STATUS and walled:
            return PageResult(url=url, status="BOT_WALL", http_status=resp.status_code,
                              note=("站点返回验证码/机器人校验页。本工具不绕过验证，"
                                    "请改用官方 API 或已授权数据源"),
                              value_state="BLOCKED")
        if resp.status_code >= 400:
            return PageResult(url=url, status="HTTP_ERROR", http_status=resp.status_code,
                              note=f"HTTP {resp.status_code}", value_state="FETCH_FAILED")
        return PageResult(url=url, status="OK", http_status=resp.status_code, html=body,
                          value_state="OBSERVED")


def sha256(text: str | bytes) -> str:
    return hashlib.sha256(text.encode("utf-8") if isinstance(text, str) else text).hexdigest()


def to_float(value: Any) -> float | None:
    """解析价格：拿不到就 None，绝不返回 0 冒充真实值。"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    import re
    text = str(value).replace(",", "").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", text)
    return float(m.group()) if m else None


def gtin_ok(code: str | None) -> bool:
    """GTIN-8/12/13/14 校验位（与服务端 datahub_service.gtin_valid 同口径）。"""
    import re
    if not code:
        return False
    digits = re.sub(r"\D", "", str(code))
    if len(digits) not in (8, 12, 13, 14):
        return False
    body, check = digits[:-1], int(digits[-1])
    total = sum(int(ch) * (3 if i % 2 == 0 else 1) for i, ch in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check
