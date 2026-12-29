"""网页监控：定时打开网页，按条件判断“有票了 / 降价了 / 页面变了”。

只做普通的网页访问。网站要求排队、验证码或者拦截自动访问时，程序不会去绕过，
只会记下错误、推送一次提醒，然后放慢检查频率。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

import httpx
from bs4 import BeautifulSoup

from .config import Watcher


def fmt_price(price: float | None) -> str:
    if price is None:
        return "?"
    price = float(price)
    return f"{price:.0f}" if price == int(price) else f"{price:.2f}"


@dataclass
class FetchResult:
    status: int | None
    text: str
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.status is not None and 200 <= self.status < 300


class Fetcher:
    """打开网页。一个程序共用一个连接池。"""

    def __init__(self, user_agent: str, timeout: float = 20.0):
        self.client = httpx.Client(
            follow_redirects=True,
            timeout=timeout,
            headers={
                "User-Agent": user_agent,
                "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-GB,en;q=0.9",
            },
        )

    def set_user_agent(self, user_agent: str) -> None:
        self.client.headers["User-Agent"] = user_agent

    def get(self, url: str) -> FetchResult:
        try:
            r = self.client.get(url)
        except httpx.HTTPError as e:
            return FetchResult(None, "", f"连不上（{type(e).__name__}）")
        if not 200 <= r.status_code < 300:
            hint = "，网站可能拦截了自动访问" if r.status_code in (403, 429) else ""
            return FetchResult(r.status_code, "", f"HTTP {r.status_code}{hint}")
        return FetchResult(r.status_code, r.text)

    def close(self) -> None:
        self.client.close()


@dataclass
class Evaluation:
    matched: bool  # 设置的条件是否全部满足
    reasons: list[str]  # 满足了哪些条件（中文说明）
    prices: list[float] = field(default_factory=list)
    min_price: float | None = None
    content_hash: str = ""


@dataclass
class Decision:
    notify: bool
    kind: str = ""  # match / cheaper / changed
    title: str = ""
    message: str = ""


def page_text(html: str, css: str | None = None) -> str:
    """网页上看得见的文字（去掉脚本和样式）。给了 css 就只取那几个元素。"""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    if css:
        text = " ".join(el.get_text(" ", strip=True) for el in soup.select(css))
    else:
        text = soup.get_text(" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()


def evaluate(w: Watcher, html: str) -> Evaluation:
    text = page_text(html, w.css)
    folded = text.casefold()
    checks: list[tuple[bool, str]] = []

    if w.contains is not None:
        checks.append((w.contains.casefold() in folded, f"页面出现了「{w.contains}」"))
    if w.not_contains is not None:
        checks.append((w.not_contains.casefold() not in folded, f"页面上已经没有「{w.not_contains}」"))

    prices: list[float] = []
    if w.price_regex:
        pattern = re.compile(w.price_regex)
        for m in pattern.finditer(text):
            raw = m.group(1) if pattern.groups else m.group(0)
            try:
                prices.append(float(raw.replace(",", "")))
            except ValueError:
                continue
    min_price = min(prices) if prices else None
    if w.max_price is not None:
        checks.append((
            min_price is not None and min_price <= w.max_price,
            f"最低价 £{fmt_price(min_price)}，不高于你设的 £{fmt_price(w.max_price)}",
        ))

    matched = bool(checks) and all(ok for ok, _ in checks)
    return Evaluation(
        matched=matched,
        reasons=[reason for ok, reason in checks if ok],
        prices=prices,
        min_price=min_price,
        content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest()[:16],
    )


def decide(w: Watcher, ev: Evaluation, prev: dict[str, Any]) -> Decision:
    """根据这次结果和上次的记录，决定要不要推送。只在“情况变了”时推送，避免刷屏。"""

    def body(detail: str) -> str:
        return detail + (f"\n{w.message}" if w.message else "")

    if ev.matched and not prev.get("last_matched"):
        return Decision(True, "match", w.name, body("；".join(ev.reasons)))
    if ev.matched and ev.min_price is not None:
        last_price = prev.get("last_notified_price")
        if last_price is not None and ev.min_price < float(last_price):
            return Decision(
                True, "cheaper", f"{w.name}：又便宜了",
                body(f"最低价降到 £{fmt_price(ev.min_price)}（上次提醒时是 £{fmt_price(last_price)}）"),
            )
    if w.notify_on_change and prev.get("last_hash") and prev["last_hash"] != ev.content_hash:
        return Decision(True, "changed", f"{w.name}：页面有变化", body("页面内容和上次不一样了，去看看有没有新消息。"))
    return Decision(False)
