# 警告：本爬虫仅用于本地技术调研学习
# 亚马逊robots.txt和用户协议禁止未经许可批量采集，禁止商用、线上对外服务
# 高频请求会触发风控、IP封禁
"""单线程 HTTP 客户端：先检查 robots，遇到风控直接终止。"""
from __future__ import annotations

import logging
import os
import random
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from curl_cffi import requests as curl_requests

LOG = logging.getLogger(__name__)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HOST = "www.amazon.com"
CAPTCHA_MARKERS = ("/errors/validatecaptcha", "enter the characters you see below",
                   "type the characters you see", "robot check")

# 软限流壳页的判据：HTTP 200 但正文很短，且不含任何真实内容标记。
#
# Amazon 请求过密时会返回**状态码正常**但正文只有 2KB 左右的页面骨架。
# 这种响应不是「页面上没有数据」，而是「根本没拿到数据」—— 两者必须区分，
# 否则会把限流当成「采集成功但没结果」，正是用户看到的错误表现。
DEGRADED_MIN_CHARS = 50_000
# 任意真实 Amazon 页面都应命中的内容标记。
CONTENT_MARKERS = ("a-price", "s-search-result", "data-asin", "zg-bdg-text",
                   "p13n-asin-index", "rsl_sug", "centerCol", "dp-container",
                   "a-price-whole", "twister-plus-inline-twister")


def looks_degraded(html: str | None, markers: tuple[str, ...] = CONTENT_MARKERS) -> bool:
    """判断响应是否为软限流壳页（HTTP 200 但没有真实内容）。"""
    if not html:
        return True
    if len(html) < DEGRADED_MIN_CHARS:
        return True
    return not any(marker in html for marker in markers)


@dataclass
class FetchResult:
    ok: bool
    url: str
    status_code: int | None = None
    html: str | None = None
    error: str | None = None

    def public_error(self) -> dict:
        return {"ok": False, "url": self.url, "status_code": self.status_code, "error": self.error}


def _allowed_url(url: str) -> bool:
    p = urlsplit(url)
    return p.scheme == "https" and p.hostname == HOST and p.port in (None, 443) and not (p.username or p.password)


class HttpClient:
    def __init__(self, min_delay: float = 2, max_delay: float = 5, timeout: float = 25,
                 session=None):
        if min_delay < 2 or max_delay < min_delay:
            raise ValueError("延迟需满足 2 <= min_delay <= max_delay")
        if timeout <= 0:
            raise ValueError("timeout 必须大于 0")
        self.min_delay, self.max_delay, self.timeout = min_delay, max_delay, timeout
        self.last_request = None
        self.session = session or curl_requests.Session(impersonate="chrome")
        self.proxy = os.getenv("PROXY_URL") or None
        if self.proxy:
            p = urlsplit(self.proxy)
            if p.scheme not in {"http", "https", "socks5", "socks5h"} or not p.hostname:
                raise ValueError("PROXY_URL 必须是 http、https、socks5 或 socks5h URL")
        self.robots = None
        self.robots_error = None

    def _request(self, url: str):
        if self.last_request is not None:
            delay = random.uniform(self.min_delay, self.max_delay)
            time.sleep(max(0, delay - (time.monotonic() - self.last_request)))
        self.last_request = time.monotonic()
        return self.session.get(url, headers={"User-Agent": UA}, timeout=self.timeout,
                                proxy=self.proxy, allow_redirects=False)

    def _load_robots(self):
        url = "https://" + HOST + "/robots.txt"
        try:
            r = self._request(url)
        except Exception as exc:
            self.robots_error = f"robots 不可达 ({type(exc).__name__})"
            LOG.error("asin=- url=%s status=- error=%s", url, self.robots_error)
            return
        LOG.info("asin=- url=%s status=%s", url, r.status_code)
        if r.status_code == 200:
            self.robots = RobotFileParser(); self.robots.parse(r.text.splitlines())
        elif r.status_code in (404, 410):
            self.robots = RobotFileParser(); self.robots.parse([])
        else:
            self.robots_error = f"robots HTTP {r.status_code}；按拒绝处理"
            LOG.error("asin=- url=%s status=%s error=ROBOTS_UNAVAILABLE", url, r.status_code)

    def get(self, url: str, asin: str | None = None) -> FetchResult:
        if not _allowed_url(url):
            LOG.error("asin=%s url=%s status=- error=UNSAFE_URL", asin or '-', url)
            return FetchResult(False, url, error="UNSAFE_URL")
        if self.robots is None and self.robots_error is None:
            self._load_robots()
        if self.robots_error or not self.robots.can_fetch(UA, url):
            LOG.error("asin=%s url=%s status=- error=ROBOTS_DISALLOWED", asin or '-', url)
            return FetchResult(False, url, error="ROBOTS_DISALLOWED: " + (self.robots_error or "禁止该路径"))
        # 不跟随重定向：目标地址可能不再符合 robots 或域名白名单。
        try:
            response = self._request(url)
        except Exception as exc:
            LOG.error("asin=%s url=%s status=- error=%s", asin or '-', url, type(exc).__name__)
            return FetchResult(False, url, error=f"NETWORK_ERROR: {type(exc).__name__}")
        status, body = response.status_code, response.text or ""
        LOG.info("asin=%s url=%s status=%s", asin or '-', url, status)
        if status in (403, 429, 503) or any(m in body.lower() for m in CAPTCHA_MARKERS):
            LOG.error("asin=%s url=%s status=%s error=BLOCKED", asin or '-', url, status)
            return FetchResult(False, url, status, error="BLOCKED: 验证码或风控响应，已停止，不重试")
        if 300 <= status < 400:
            LOG.error("asin=%s url=%s status=%s error=REDIRECT", asin or '-', url, status)
            return FetchResult(False, url, status, error="REDIRECT: 不自动跟随，请人工检查目标和 robots")
        if status != 200:
            LOG.error("asin=%s url=%s status=%s error=HTTP_ERROR", asin or '-', url, status)
            return FetchResult(False, url, status, error="HTTP_ERROR")
        if looks_degraded(body):
            # 软限流：明确报限流，不返回「成功但无数据」，也不自动重试。
            LOG.error("asin=%s url=%s status=%s error=THROTTLED", asin or '-', url, status)
            return FetchResult(False, url, status, body,
                               error="THROTTLED: 站点返回截断壳页（HTTP 200 但无真实内容），"
                                     "属软限流；请降低频率后重试，本工具不绕过限流")
        return FetchResult(True, url, status, body)
