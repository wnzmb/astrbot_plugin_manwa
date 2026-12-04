"""漫蛙 HTTP 客户端：域名兜底、列表/详情/章节/图片下载。

站点是 PHP 服务端渲染，没有 JSON API：
  搜索  /search?keyword=&page=
  书库  /booklist?tag=&gender=&area=&end=&sort=&page=
  详情  /book/<bookId>
  章节  /chapter/<chapterId>
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import aiohttp
from astrbot.api import logger

from . import parsing
from .config import PluginSettings
from .crypto import decrypt_image
from .models import Chapter, Comic

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


class ManwaError(Exception):
    """源站错误（不可达、404、解析为空）。"""


def normalize_id(value) -> str:
    """接受 123 / /book/123 / 完整 URL，统一成数字串。"""
    text = str(value or "").strip()
    match = re.search(r"(\d+)", text)
    return match.group(1) if match else ""


class ManwaClient:
    def __init__(self, settings: PluginSettings):
        self.settings = settings
        self._session: aiohttp.ClientSession | None = None
        self._session_lock = asyncio.Lock()
        self.current_domain = settings.domains[0] if settings.domains else settings.domain

    # ---------------- 会话 ----------------
    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session and not self._session.closed:
            return self._session
        async with self._session_lock:
            if self._session and not self._session.closed:
                return self._session
            connector = None
            proxy = (self.settings.proxy_url or "").strip()
            if self.settings.use_proxy and proxy.lower().startswith("socks"):
                try:
                    from aiohttp_socks import ProxyConnector

                    connector = ProxyConnector.from_url(proxy)
                except Exception as exc:  # 依赖缺失时明确报错，不要静默直连
                    raise ManwaError(
                        f"SOCKS 代理需要 aiohttp-socks 依赖：{exc}"
                    ) from exc
            timeout = aiohttp.ClientTimeout(total=self.settings.request_timeout)
            self._session = aiohttp.ClientSession(
                timeout=timeout,
                connector=connector,
                headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"},
            )
            return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None

    def _headers(self, referer: str | None = None) -> dict:
        headers = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"}
        headers["Referer"] = referer or f"https://{self.current_domain}/"
        return headers

    def abs_url(self, url: str) -> str:
        url = (url or "").strip()
        if not url:
            return ""
        if url.startswith("//"):
            url = "https:" + url
        elif not url.startswith("http"):
            url = f"https://{self.current_domain}/" + url.lstrip("/")

        host_override = (self.settings.img_host or "").strip().rstrip("/")
        if host_override and "/static/upload" in url:
            if not host_override.startswith("http"):
                host_override = "https://" + host_override
            from urllib.parse import urlsplit

            parts = urlsplit(url)
            return f"{host_override}{parts.path}" + (f"?{parts.query}" if parts.query else "")
        return url

    def _domain_order(self) -> list[str]:
        domains = self.settings.domains
        if not domains:
            return [self.settings.domain]
        if self.current_domain in domains:
            index = domains.index(self.current_domain)
            return domains[index:] + domains[:index]
        return domains

    def failover_domain(self) -> bool:
        """把当前域名切到下一个可用候选；没有别的候选时返回 False。

        下载重试里用：图片连续失败时切一个源站再试，和 jmcomic 的
        `failover_domain` 行为一致（只切域名，不清缓存）。
        """
        domains = self.settings.domains
        if len(domains) <= 1:
            return False
        order = self._domain_order()
        if self.current_domain not in order:
            self.current_domain = order[0]
            return True
        index = order.index(self.current_domain)
        candidates = order[index + 1:] + order[:index]
        candidates = [item for item in candidates if item != self.current_domain]
        if not candidates:
            return False
        self.current_domain = candidates[0]
        logger.warning(f"下载失败，切换域名重试：{self.current_domain}")
        return True

    # ---------------- 请求 ----------------
    async def fetch(self, path: str, referer: str | None = None) -> str:
        """按域名顺序重试 GET，返回页面 HTML。"""
        session = await self._ensure_session()
        proxy = None
        if self.settings.use_proxy and self.settings.proxy_url:
            if not self.settings.proxy_url.lower().startswith("socks"):
                proxy = self.settings.proxy_url
        errors: list[str] = []
        for domain in self._domain_order():
            url = f"https://{domain}{path}"
            for attempt in range(self.settings.client_retry_times):
                try:
                    async with session.get(
                        url, headers=self._headers(referer), proxy=proxy
                    ) as resp:
                        if resp.status != 200:
                            errors.append(f"{domain} HTTP {resp.status}")
                            break
                        body = await resp.text(errors="ignore")
                        if not body or len(body) < 200:
                            errors.append(f"{domain} 空响应")
                            break
                        self.current_domain = domain
                        return body
                except Exception as exc:
                    errors.append(f"{domain} {type(exc).__name__}: {exc}")
                    await asyncio.sleep(min(2, 0.5 * (attempt + 1)))
        raise ManwaError("源站不可达：" + "；".join(errors[-3:]))

    async def ping(self, domain: str) -> tuple[bool, str]:
        session = await self._ensure_session()
        url = f"https://{domain}/"
        try:
            async with session.get(url, headers=self._headers(), timeout=aiohttp.ClientTimeout(total=12)) as resp:
                body = await resp.text(errors="ignore")
                if resp.status == 200 and len(body) > 1000:
                    return True, f"{resp.status} / {len(body)}B"
                return False, f"HTTP {resp.status} / {len(body)}B"
        except Exception as exc:
            return False, f"{type(exc).__name__}: {exc}"

    # ---------------- 发布页发现域名 ----------------
    async def _fetch_url(self, url: str, timeout: int = 15) -> str:
        session = await self._ensure_session()
        proxy = None
        if self.settings.use_proxy and self.settings.proxy_url:
            if not self.settings.proxy_url.lower().startswith("socks"):
                proxy = self.settings.proxy_url
        async with session.get(
            url,
            headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"},
            proxy=proxy,
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as resp:
            if resp.status != 200:
                raise ManwaError(f"HTTP {resp.status}")
            return await resp.text(errors="ignore")

    async def discover_domains(self) -> tuple[list[str], list[str]]:
        """从官方发布页抓当前域名池（站点没有 API，只能读页面）。

        主来源：备用跳转页 fuwbp.cc/mw666，页面里把候选域名 base64 塞在 atob() 中；
        兜底：走失页 mwmissing1.cc 的外链（永久地址/APP 页）。
        返回 (候选域名列表, 抓取过程说明)。
        """
        import base64
        import json
        from urllib.parse import urlsplit

        domains: list[str] = []
        notes: list[str] = []

        def add(host: str):
            host = (host or "").strip().lower()
            for prefix in ("www.",):
                if host.startswith(prefix):
                    host = host[len(prefix):]
            if not host or host in domains:
                return
            if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", host):
                return
            if "cloudfront" in host or "gmail" in host:
                return
            # 发布页/跳转器本身不是漫画站，别推荐给用户
            if host in {"fuwbp.cc", "mwmissing1.cc"}:
                return
            domains.append(host)

        try:
            html = await self._fetch_url("https://fuwbp.cc/mw666")
            pool: list[str] = []
            for match in re.finditer(r"atob\('([A-Za-z0-9+/=]+)'\)", html):
                try:
                    raw = base64.b64decode(match.group(1)).decode("utf-8", "ignore")
                    values = json.loads(raw)
                except Exception:
                    continue
                for value in values if isinstance(values, list) else []:
                    host = urlsplit(str(value)).hostname or ""
                    if host:
                        pool.append(host)
            for host in pool:
                add(host)
            notes.append(f"发布页 fuwbp.cc/mw666：{len(pool)} 个候选")
        except Exception as exc:
            notes.append(f"发布页读取失败（{type(exc).__name__}）")

        if not domains:
            try:
                html = await self._fetch_url("https://mwmissing1.cc/")
                hosts = re.findall(r'href="https?://([^/"]+)/?', html)
                for host in hosts:
                    if "manwa" in host or host.endswith(".me") or host.endswith(".cc"):
                        add(host)
                notes.append(f"走失页：{len(domains)} 个候选")
            except Exception as exc:
                notes.append(f"走失页读取失败（{type(exc).__name__}）")

        return domains, notes

    # ---------------- 列表 ----------------
    def _cards_to_comics(self, cards: list[dict]) -> list[Comic]:
        return [
            Comic(id=card["id"], title=card["title"], cover=self.abs_url(card["cover"]))
            for card in cards
        ]

    async def search(self, keyword: str, page: int = 1) -> list[Comic]:
        from urllib.parse import quote

        html = await self.fetch(f"/search?keyword={quote(keyword)}&page={int(page)}")
        return self._cards_to_comics(parsing.parse_cards(html))

    async def browse(
        self,
        tag: str = "",
        gender: str = "-1",
        area: str = "",
        end: str = "",
        sort: str = "-1",
        page: int = 1,
    ) -> list[Comic]:
        from urllib.parse import quote

        path = (
            f"/booklist?tag={quote(tag or '')}&gender={gender or '-1'}"
            f"&area={area or ''}&end={end or ''}&sort={sort or '-1'}&page={int(page)}"
        )
        html = await self.fetch(path)
        return self._cards_to_comics(parsing.parse_cards(html))

    # ---------------- 详情 ----------------
    async def detail(self, book_id: str) -> Comic:
        book_id = normalize_id(book_id)
        if not book_id:
            raise ManwaError("书号不合法")
        html = await self.fetch(f"/book/{book_id}")
        data = parsing.parse_detail(html)
        chapters_raw = parsing.parse_chapters(html)
        chapters: list[Chapter] = []
        for index, item in enumerate(chapters_raw, start=1):
            chapters.append(Chapter(id=item["id"], title=item["title"], index=index))
        if not data["title"] and not chapters:
            raise ManwaError(f"未取到 /book/{book_id} 的详情，可能已下架或域名变更")
        return Comic(
            id=book_id,
            title=data["title"] or f"漫画 {book_id}",
            cover=self.abs_url(data["cover"]),
            author=data["author"],
            status=data["status"],
            region=data["region"],
            kind=data["kind"],
            description=data["description"],
            update_time=data["update_time"],
            tags=data["tags"],
            chapters=chapters,
        )

    async def chapter_images(self, chapter_id: str) -> list[str]:
        chapter_id = normalize_id(chapter_id)
        if not chapter_id:
            raise ManwaError("章节号不合法")
        html = await self.fetch(f"/chapter/{chapter_id}")
        images = [self.abs_url(url) for url in parsing.parse_images(html)]
        if not images:
            raise ManwaError(f"章节 {chapter_id} 没有解析到图片")
        return images

    async def chapter_context(self, chapter_id: str) -> dict:
        """单话入口（用户只给了章节号）：拿书号、标题和图片地址。"""
        chapter_id = normalize_id(chapter_id)
        if not chapter_id:
            raise ManwaError("章节号不合法")
        html = await self.fetch(f"/chapter/{chapter_id}")
        images = [self.abs_url(url) for url in parsing.parse_images(html)]
        if not images:
            raise ManwaError(f"章节 {chapter_id} 没有解析到图片")
        book_id = ""
        book_match = re.search(r'href="/book/(\d+)"', html)
        if book_match:
            book_id = book_match.group(1)
        title = ""
        chapter_title = ""
        chapter_index = 1
        if book_id:
            try:
                title = (await self.detail(book_id)).title
            except Exception:
                title = ""
        title_match = re.search(r"<title>(.*?)</title>", html, re.S)
        if title_match:
            raw = parsing.clean(title_match.group(1))
            chapter_match = re.search(r"第\s*(\d+)\s*话[^-]*", raw)
            if chapter_match:
                chapter_index = int(chapter_match.group(1))
                chapter_title = chapter_match.group(0).strip()
            if not title:
                raw = re.sub(r"[-_|].*?在线阅读.*$", "", raw)
                raw = re.split(r"\s*[-_|]\s*第\s*\d+\s*话", raw)[0]
                title = raw.strip()
        return {
            "id": chapter_id,
            "book_id": book_id,
            "title": title,
            "chapter_title": chapter_title,
            "chapter_index": chapter_index,
            "images": images,
        }

    async def probe(self, target_id: str) -> tuple[str, object]:
        """判断一个数字是书号还是章节号：先试详情，再试章节页。"""
        target_id = normalize_id(target_id)
        try:
            comic = await self.detail(target_id)
            if comic.chapters:
                return "book", comic
        except Exception:
            pass
        images = await self.chapter_images(target_id)
        return "chapter", images

    # ---------------- 图片 ----------------
    async def download_image(self, url: str, dest: Path) -> Path:
        """单图下载：重试 + .part 原子落盘。已存在且非空则直接复用。"""
        dest = Path(dest)
        if dest.exists() and dest.stat().st_size > 64:
            return dest
        dest.parent.mkdir(parents=True, exist_ok=True)
        session = await self._ensure_session()
        proxy = None
        if self.settings.use_proxy and self.settings.proxy_url:
            if not self.settings.proxy_url.lower().startswith("socks"):
                proxy = self.settings.proxy_url
        last_error: Exception | None = None
        for attempt in range(self.settings.download_retry_times):
            try:
                async with session.get(
                    url, headers=self._headers(), proxy=proxy
                ) as resp:
                    if resp.status != 200:
                        raise ManwaError(f"HTTP {resp.status}")
                    data = await resp.read()
                    if len(data) < 64:
                        raise ManwaError(f"图片过小 {len(data)}B")
                    # 站内正文图是 AES 加密的 webp，落盘前解成明文
                    try:
                        data = decrypt_image(data)
                    except ValueError as exc:
                        raise ManwaError(f"图片解密失败：{exc}")
                    temp = dest.with_suffix(dest.suffix + ".part")
                    temp.write_bytes(data)
                    temp.replace(dest)
                    return dest
            except Exception as exc:
                last_error = exc
                await asyncio.sleep(self.settings.download_retry_interval)
        logger.warning(f"图片下载失败 {url}: {last_error}")
        raise ManwaError(f"图片下载失败：{last_error}")
