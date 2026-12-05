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
from urllib.parse import urlsplit

import aiohttp
from astrbot.api import logger

from . import parsing
from .config import DEFAULT_DOMAIN, PluginSettings, normalize_host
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
        self.current_domain = settings.domains[0] if settings.domains else DEFAULT_DOMAIN
        # 发布页发现且通过内容校验的域名（由 DomainService 注入并持久化）
        self.dynamic_hosts: list[str] = []
        self._rank_cache: tuple[float, list[dict]] | None = None

    # ---------------- 会话 ----------------
    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session and not self._session.closed:
            return self._session
        async with self._session_lock:
            if self._session and not self._session.closed:
                return self._session
            connector = None
            proxy = (self.settings.proxy_url or "").strip()
            if self.settings.use_proxy and proxy:
                if proxy.lower().startswith("socks"):
                    try:
                        from aiohttp_socks import ProxyConnector

                        connector = ProxyConnector.from_url(proxy)
                    except Exception as exc:  # 依赖缺失时明确报错，不要静默直连
                        raise ManwaError(
                            f"SOCKS 代理需要 aiohttp-socks 依赖：{exc}"
                        ) from exc
                else:
                    parsed = urlsplit(proxy)
                    if parsed.scheme not in ("http", "https") or not parsed.hostname:
                        raise ManwaError(
                            f"代理地址无效：{proxy}（需要 http://host:port 或 socks5://host:port）"
                        )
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
        return url

    def set_dynamic_hosts(self, hosts) -> None:
        """注入已校验的域名；只追加，不覆盖用户配置的主域名。"""
        ordered: list[str] = []
        for item in hosts or []:
            host = normalize_host(item)
            if host and host not in ordered:
                ordered.append(host)
        self.dynamic_hosts = ordered

    def domain_list(self) -> list[str]:
        """配置域名（含内置）在前，动态发现的可用域名在后，去重保序。"""
        result: list[str] = []
        for host in [*self.settings.domains, *self.dynamic_hosts]:
            host = (host or "").strip().strip("/")
            if host and host not in result:
                result.append(host)
        return result

    def _domain_order(self) -> list[str]:
        domains = self.domain_list()
        if not domains:
            return [self.current_domain] if self.current_domain else []
        if self.current_domain in domains:
            index = domains.index(self.current_domain)
            return domains[index:] + domains[:index]
        return domains

    def failover_domain(self) -> bool:
        """把当前域名切到下一个可用候选；没有别的候选时返回 False。

        下载重试里用：图片连续失败时切一个源站再试，和 jmcomic 的
        `failover_domain` 行为一致（只切域名，不清缓存）。
        """
        domains = self.domain_list()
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
                        final_host = (resp.url.host or "").lower()
                        if final_host and final_host != domain.lower():
                            errors.append(f"{domain} 跳转到 {final_host}")
                            break
                        if resp.status != 200:
                            errors.append(f"{domain} HTTP {resp.status}")
                            break
                        body = await resp.text(errors="ignore")
                        if not body or len(body) < 200:
                            errors.append(f"{domain} 空响应")
                            break
                        # 域名被停放/劫持时可能 200 返回 Google 搜索页，
                        # 这种页面解析出来是 0 条结果，必须当失败切下一个域名
                        if "<title>Google</title>" in body[:5000]:
                            errors.append(f"{domain} 返回了 Google 页面")
                            break
                        self.current_domain = domain
                        return body
                except Exception as exc:
                    errors.append(f"{domain} {type(exc).__name__}: {exc}")
                    await asyncio.sleep(min(2, 0.5 * (attempt + 1)))
        raise ManwaError("源站不可达：" + "；".join(errors[-3:]))

    async def ping(self, domain: str, deep: bool = False) -> tuple[bool, str]:
        """探测域名是否真的是漫蛙站点。

        只判 HTTP 200 会被“域名过期后被停放/劫持”骗到：发布页给出的
        manwaun.cc 等四个域名现在 302 到 www.google.com 并返回 200。
        所以要求最终主机没跑到别家，且页面里能找到漫蛙的标记。
        deep=True 时再请求一次已知书号，确认详情模板能解析。
        """
        session = await self._ensure_session()
        url = f"https://{domain}/"
        try:
            async with session.get(url, headers=self._headers(), timeout=aiohttp.ClientTimeout(total=12)) as resp:
                body = await resp.text(errors="ignore")
                final_host = (resp.url.host or "").lower()
                if resp.status != 200:
                    return False, f"HTTP {resp.status} / {len(body)}B"
                if final_host and final_host != domain.lower():
                    return False, f"跳转到 {final_host}"
                if len(body) < 5000 or ("漫蛙" not in body and "/book/" not in body):
                    return False, f"不是漫蛙页面（{len(body)}B）"
                if deep:
                    async with session.get(
                        f"https://{domain}/book/552481",
                        headers=self._headers(),
                        timeout=aiohttp.ClientTimeout(total=15),
                    ) as detail:
                        html = await detail.text(errors="ignore")
                        if detail.status != 200 or "detail-main-info-title" not in html:
                            return False, f"详情页不可用（HTTP {detail.status}）"
                return True, f"{resp.status} / {len(body)}B"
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
        comics, _has_next = await self.search_page(keyword, page)
        return comics

    async def search_page(self, keyword: str, page: int = 1) -> tuple[list[Comic], bool]:
        """搜索页：返回结果和站点分页控件的“还有下一页”。"""
        from urllib.parse import quote

        html = await self.fetch(f"/search?keyword={quote(keyword)}&page={int(page)}")
        comics = self._cards_to_comics(parsing.parse_cards(html))
        has_next = bool(parsing.parse_pagination(html).get("has_next"))
        return comics, has_next

    async def browse(
        self,
        tag: str = "",
        gender: str = "-1",
        area: str = "",
        end: str = "",
        sort: str = "-1",
        page: int = 1,
    ) -> list[Comic]:
        comics, _has_next = await self.browse_page(
            tag=tag,
            gender=gender,
            area=area,
            end=end,
            sort=sort,
            page=page,
        )
        return comics

    async def browse_page(
        self,
        tag: str = "",
        gender: str = "-1",
        area: str = "",
        end: str = "",
        sort: str = "-1",
        page: int = 1,
    ) -> tuple[list[Comic], bool]:
        from urllib.parse import quote

        path = (
            f"/booklist?tag={quote(tag or '')}&gender={gender or '-1'}"
            f"&area={area or ''}&end={end or ''}&sort={sort or '-1'}&page={int(page)}"
        )
        html = await self.fetch(path)
        comics = self._cards_to_comics(parsing.parse_cards(html))
        has_next = bool(parsing.parse_pagination(html).get("has_next"))
        return comics, has_next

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

    async def chapter_page_count(self, chapter_id: str) -> int:
        """只数页数，给话列表补页数用；不建目录、不落图。"""
        images = await self.chapter_images(chapter_id)
        return len(images)

    async def rank_sections(self, max_age: int = 300) -> list[dict]:
        """排行榜页一页同时给三个榜，5 分钟内复用同一份解析结果。"""
        import time

        now = time.monotonic()
        if self._rank_cache and now - self._rank_cache[0] < max_age:
            return self._rank_cache[1]
        html = await self.fetch("/rank")
        sections = parsing.parse_rank_sections(html)
        if not sections:
            raise ManwaError("排行榜页没有解析到任何榜单")
        self._rank_cache = (now, sections)
        return sections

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
                chapter_title = re.sub(
                    r"\s*[-_|]?\s*在线阅读.*$", "", chapter_title
                ).strip()
                while True:
                    stripped = re.sub(
                        r"^第\s*\d+\s*话\s*[:：]?\s*", "", chapter_title
                    ).strip()
                    if stripped == chapter_title:
                        break
                    chapter_title = stripped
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

    async def download_static(self, url: str, dest: Path) -> Path:
        """封面/静态图下载：不做过 AES 解密，重试 + .part 原子落盘。"""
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
        for _attempt in range(self.settings.download_retry_times):
            try:
                async with session.get(
                    url, headers=self._headers(), proxy=proxy
                ) as resp:
                    if resp.status != 200:
                        raise ManwaError(f"HTTP {resp.status}")
                    data = await resp.read()
                    if len(data) < 64:
                        raise ManwaError(f"文件过小 {len(data)}B")
                    temp = dest.with_suffix(dest.suffix + ".part")
                    temp.write_bytes(data)
                    temp.replace(dest)
                    return dest
            except Exception as exc:
                last_error = exc
                await asyncio.sleep(self.settings.download_retry_interval)
        logger.warning(f"静态文件下载失败 {url}: {last_error}")
        raise ManwaError(f"静态文件下载失败：{last_error}")
