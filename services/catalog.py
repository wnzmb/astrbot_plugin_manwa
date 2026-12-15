"""业务层：搜索/分类/详情/话列表/排行榜的取数与文案格式化。"""

from __future__ import annotations

import asyncio
import random
import re

from astrbot.api import logger

from ..core.client import ManwaError
from ..core.config import AREA_OPTIONS, END_OPTIONS, GENDER_OPTIONS, SORT_OPTIONS
from ..core.parsing import display_rank_type


class CatalogService:
    def __init__(self, settings, client, text, cache=None):
        self.settings = settings
        self.client = client
        self.text = text
        self.cache = cache
        self._inflight: dict[str, asyncio.Task] = {}
        self._prefetch_tasks: dict[str, asyncio.Task] = {}
        self._prefetch_semaphore: asyncio.Semaphore | None = None

    # ---------------- 取数 ----------------
    async def search(self, keyword: str, page: int = 1):
        comics, _has_next = await self.search_page(keyword, page)
        return comics

    async def search_page(self, keyword: str, page: int = 1):
        return await self.client.search_page(keyword, page)

    async def browse(
        self,
        tag: str = "",
        gender: str = "全部",
        area: str = "全部",
        end: str = "全部",
        sort: str = "最新",
        page: int = 1,
    ):
        comics, _has_next = await self.browse_page(
            tag=tag, gender=gender, area=area, end=end, sort=sort, page=page
        )
        return comics

    async def browse_page(
        self,
        tag: str = "",
        gender: str = "全部",
        area: str = "全部",
        end: str = "全部",
        sort: str = "最新",
        page: int = 1,
    ):
        return await self.client.browse_page(
            tag=tag or "",
            gender=GENDER_OPTIONS.get(gender, "-1"),
            area=AREA_OPTIONS.get(area, ""),
            end=END_OPTIONS.get(end, ""),
            sort=SORT_OPTIONS.get(sort, "-1"),
            page=page,
        )

    async def detail(self, book_id: str):
        comic = await self.client.detail(book_id)
        self.apply_cached_pages(comic)
        return comic

    async def rank(self, rank_type: str = "hot"):
        sections = await self.client.rank_sections()
        for section in sections:
            if section.get("type") == rank_type:
                return section
        return sections[0] if sections else None

    async def rank_sections(self):
        """排行榜页一次给多个榜单，供随机抽漫合并取样。"""
        return await self.client.rank_sections()

    # ---------------- 话页数 ----------------
    @staticmethod
    def chapter_pages(chapter) -> int:
        try:
            return int(getattr(chapter, "pages", 0) or 0)
        except (TypeError, ValueError):
            return 0

    def apply_cached_pages(self, comic) -> None:
        """详情页刚解析出来时，先用 metadata 里已有的页数补上，避免重复请求。"""
        if self.cache is None or comic is None:
            return
        cached = self.cache.read_chapter_pages(comic.id)
        if not cached:
            return
        for chapter in comic.chapters:
            if self.chapter_pages(chapter) <= 0:
                count = cached.get(str(chapter.id), 0)
                if count > 0:
                    chapter.pages = count

    async def _fetch_page_count(self, chapter):
        """前台/后台共用的单话页数任务；同一话不重复请求。"""
        chapter_id = str(getattr(chapter, "id", "") or "")
        if not chapter_id or self.client is None:
            return None
        existing = self._inflight.get(chapter_id)
        if existing is not None:
            try:
                return await existing
            except Exception:
                return None
        task = asyncio.create_task(self.client.chapter_page_count(chapter_id))
        self._inflight[chapter_id] = task
        try:
            count = await task
            if count and count > 0:
                chapter.pages = int(count)
                return chapter_id, int(count), int(getattr(chapter, "index", 0) or 0)
            return None
        except Exception as exc:
            logger.warning(f"获取第{getattr(chapter, 'index', '?')}话页数失败: {exc}")
            return None
        finally:
            self._inflight.pop(chapter_id, None)

    async def enrich_chapter_pages(self, comic, chapters, start_index: int = 1) -> dict:
        """为当前可见的话补齐页数，并写回 metadata 供下次直接复用。

        和 jmcomic 同构：mwv 只补前 10 话、mwlist 只补当前页，第一次查看一本
        最多多 10 个请求，之后全走 metadata。
        """
        visible = list(chapters or [])
        if not visible or self.client is None:
            return {}
        cached = self.cache.read_chapter_pages(comic.id) if self.cache is not None else {}
        counts: dict[str, int] = {}
        indexes: dict[str, int] = {}
        missing = []
        for offset, chapter in enumerate(visible):
            chapter_id = str(getattr(chapter, "id", "") or "")
            if not chapter_id:
                continue
            if int(getattr(chapter, "index", 0) or 0) <= 0:
                chapter.index = start_index + offset
            indexes[chapter_id] = int(chapter.index)
            count = self.chapter_pages(chapter)
            if count <= 0:
                count = cached.get(chapter_id, 0)
                if count > 0:
                    chapter.pages = count
            if count > 0:
                counts[chapter_id] = count
            else:
                missing.append(chapter)

        if not missing:
            return counts

        results = await asyncio.gather(*(self._fetch_page_count(chapter) for chapter in missing))
        fetched: dict[str, tuple[int, int]] = {}
        for result in results:
            if not result:
                continue
            chapter_id, count, index = result
            counts[chapter_id] = count
            fetched[chapter_id] = (index, count)
        if fetched and self.cache is not None:
            self.cache.set_chapter_page_counts(comic.id, fetched)
        return counts

    def schedule_page_prefetch(self, comic, chapters, start_index: int, page_size: int):
        """当前页之后预取 N 页话页数；同一本只跑一个后台任务。"""
        pages = int(getattr(self.settings, "page_prefetch_pages", 0) or 0)
        if pages <= 0 or self.client is None:
            return
        book_key = str(comic.id)
        task = self._prefetch_tasks.get(book_key)
        if task is not None and not task.done():
            return
        chapters = list(chapters or [])
        page_size = max(1, int(page_size or 1))
        start = max(0, int(start_index or 0))
        end = min(len(chapters), start + pages * page_size)
        targets = [(index + 1, chapters[index]) for index in range(start, end)]
        if not targets:
            return
        try:
            task = asyncio.create_task(self._prefetch_pages(comic, targets))
        except RuntimeError:
            return
        self._prefetch_tasks[book_key] = task

        def cleanup(done):
            if self._prefetch_tasks.get(book_key) is done:
                self._prefetch_tasks.pop(book_key, None)

        task.add_done_callback(cleanup)

    async def _prefetch_pages(self, comic, targets):
        """后台批量补齐；每 10 话合并写一次 metadata，避免频繁落盘。"""
        if self._prefetch_semaphore is None:
            self._prefetch_semaphore = asyncio.Semaphore(2)
        try:
            async with self._prefetch_semaphore:
                cached = self.cache.read_chapter_pages(comic.id) if self.cache is not None else {}
                pending = [
                    chapter
                    for _position, chapter in targets
                    if self.chapter_pages(chapter) <= 0
                    and not cached.get(str(getattr(chapter, "id", "")))
                ]
                semaphore = asyncio.Semaphore(3)

                async def fetch_one(chapter):
                    async with semaphore:
                        return await self._fetch_page_count(chapter)

                for offset in range(0, len(pending), 10):
                    batch = pending[offset:offset + 10]
                    results = await asyncio.gather(*(fetch_one(chapter) for chapter in batch))
                    fetched = {}
                    for result in results:
                        if not result:
                            continue
                        chapter_id, count, index = result
                        fetched[chapter_id] = (index, count)
                    if fetched and self.cache is not None:
                        self.cache.set_chapter_page_counts(comic.id, fetched)
                    if offset + 10 < len(pending):
                        await asyncio.sleep(0.2)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(f"后台预取话页数失败（MW{comic.id}）: {exc}")

    # ---------------- 文案 ----------------
    def format_list(self, title: str, comics: list, page: int, next_cmd: str, note: str = "") -> str:
        lines = [f"📚 {title}"]
        if not comics:
            lines.append("没有找到结果，换个关键词/标签试试。")
            lines.append("可以先用 /mwcat 浏览分类，或 /mws <关键词> 换词重搜。")
            return "\n".join(lines)
        lines.append(f"第 {page} 页 · 本页 {len(comics)} 条")
        if note:
            lines.append(note)
        limit = int(getattr(self.settings, "list_page_limit", 0) or 0)
        shown = comics[:limit] if limit > 0 else comics
        if limit > 0 and len(comics) > limit:
            lines.append(f"只显示前 {limit} 条（list_page_limit），其余可到站点看或用 /mwv <漫画ID>")
        lines.append("")
        for index, comic in enumerate(shown, start=1):
            line = f"{index}. [MW{comic.id}] {self.text.safe_text(comic.title, self.settings.convert_title)}"
            lines.append(line)
        lines.append("")
        lines.append("看详情：/mwv <漫画ID>   下载：/mw <漫画ID>")
        if next_cmd:
            lines.append(f"下一页：{next_cmd}（或发「下页」）")
        return "\n".join(lines)

    def format_chapter_line(self, chapter, index: int | None = None) -> str:
        """统一 mwv/mwlist 的章节行：第n话 [MW章节id] 标题（N页）。"""
        position = int(index or getattr(chapter, "index", 0) or 0)
        raw_title = self.text.safe_text(
            getattr(chapter, "title", "") or "",
            getattr(self.settings, "convert_title", True),
        )
        # 章节标题常写成「第1话 第1话：xxx」，把重复的话号前缀全部剥掉
        while True:
            stripped = re.sub(r"^第\s*\d+\s*话\s*[:：]?\s*", "", raw_title).strip()
            if stripped == raw_title:
                break
            raw_title = stripped
        title = raw_title[:50] if raw_title else ""
        pages = self.chapter_pages(chapter)
        if title:
            suffix = f"{title}（{pages}页）" if pages else title
        else:
            suffix = f"（无标题，{pages}页）" if pages else "（无标题）"
        return f"第{position}话 [MW{getattr(chapter, 'id', '')}] {suffix}"

    def format_detail(self, comic, show_author=True, show_tags=True) -> str:
        safe_title = self.text.safe_text(comic.title, self.settings.convert_title)
        sep = "━━━━━━━━━━━━━━━"
        lines = [
            sep,
            f"  📖 标题:  {safe_title}",
            f"  🆔 ID:    MW{comic.id}",
        ]
        if show_author:
            author = (
                self.text.safe_text(
                    comic.author, getattr(self.settings, "convert_author", True)
                )
                if comic.author
                else "无"
            )
            lines.append(f"  ✍️ 作者:  {author}")
        lines.append(sep)
        lines.append(f"  📅 最后更新:  {comic.update_time or '未知'}")
        page_label, page_value = self.detail_page_info(comic)
        lines.append(f"  📄 {page_label}:    {page_value}")

        meta = [value for value in (comic.status, comic.region, comic.kind) if value]
        if meta:
            lines.append(f"  📋 分类:      {' / '.join(meta)}")

        if show_tags:
            convert_tags = getattr(self.settings, "convert_tags", True)
            tags = [
                self.text.safe_text(tag, convert_tags) for tag in (comic.tags or [])
            ]
            lines.append(f"  🏷️ 标签:  {', '.join(tags) if tags else '无'}")

        if comic.description:
            desc = self.text.safe_text(comic.description)
            lines.append(sep)
            lines.append(f"  📝 简介:  {desc}")

        lines.append(sep)
        lines.append(f"  📑 共{comic.chapter_count}话：")
        if comic.chapters:
            for chapter in comic.chapters[:10]:
                lines.append(f"     {self.format_chapter_line(chapter, chapter.index)}")
            if len(comic.chapters) > 10:
                lines.append(
                    f"     ... 共{len(comic.chapters)}话，仅显示前10话"
                    f"（查看全部：/mwlist {comic.id}）"
                )
            lines.append(
                "     💡 前方编号为网站话序号，方括号后为漫画自身的章节标题（两者可能不同）"
            )
        else:
            lines.append("     暂无话")

        lines.append(sep)
        lines.append(
            f"💡 /mwlist {comic.id} 话列表 | /mw {comic.id} PDF | /mwzip {comic.id} ZIP"
        )
        return "\n".join(lines)

    def detail_page_info(self, comic) -> tuple[str, str]:
        """详情页页数：全部话都有页数才叫总页数，否则只报已抓取范围。"""
        chapters = list(comic.chapters or [])
        if not chapters:
            return "总页数", "未知"
        known = [chapter for chapter in chapters if self.chapter_pages(chapter) > 0]
        if not known:
            return "总页数", "未知"
        total_pages = sum(self.chapter_pages(chapter) for chapter in known)
        if len(known) == len(chapters):
            return "总页数", f"{total_pages} 页"
        is_prefix = [chapter.index for chapter in known] == list(
            range(1, len(known) + 1)
        )
        if is_prefix:
            return "已抓取", f"前 {len(known)} 话共 {total_pages} 页"
        return "已抓取", f"{len(known)} 话共 {total_pages} 页"

    def detail_page_summary(self, comic) -> str:
        """兼容旧调用：返回带 emoji 的单行页数说明。"""
        label, value = self.detail_page_info(comic)
        return f"📄 {label}:    {value}"

    def format_rank(self, section: dict, page: int) -> tuple[str, int, str]:
        """排行榜文案：站点一页给全量（约 50 本），这里按 per_page 分页。"""
        items = list(section.get("items") or [])
        name = section.get("name") or "排行榜"
        per_page = max(1, int(self.settings.per_page))
        total_pages = max(1, (len(items) + per_page - 1) // per_page)
        page = min(max(1, page), total_pages)
        chunk = items[(page - 1) * per_page: page * per_page]
        lines = [
            f"🏆 {name} · 第 {page}/{total_pages} 页",
            f"共 {len(items)} 本 | 数据来自 /rank",
            "",
        ]
        offset = (page - 1) * per_page
        for index, item in enumerate(chunk, start=offset + 1):
            if isinstance(item, dict):
                comic_id = item.get("id", "")
                title = item.get("title", "")
            else:
                comic_id = getattr(item, "id", "")
                title = getattr(item, "title", "")
            lines.append(
                f"{index}. [MW{comic_id}] "
                f"{self.text.safe_text(title, self.settings.convert_title)}"
            )
        next_cmd = ""
        if page < total_pages:
            # section["type"] 是站点 data-type（新番榜是 newest），
            # 提示文案要用用户能输入的展示名（new），否则命令看着像拼错了（E2E-05）。
            next_cmd = f"/mwrank {display_rank_type(section.get('type'))} {page + 1}"
            lines.append("")
            lines.append(f"下一页：{next_cmd}（或发「下页」）")
        lines.append("")
        lines.append("其它榜：/mwrank hot 人气 | /mwrank new 新番 | /mwrank end 完结")
        return "\n".join(lines), total_pages, next_cmd

    def chapter_page(self, comic, page: int):
        per_page = self.settings.per_page
        total = comic.chapter_count
        total_pages = max(1, (total + per_page - 1) // per_page)
        page = min(max(1, page), total_pages)
        start = (page - 1) * per_page
        chunk = comic.chapters[start:start + per_page]
        title = self.text.safe_text(comic.title, self.settings.convert_title)
        lines = [
            f"📚 {title}",
            f"🆔 MW{comic.id} | 共{total}话 | 第{page}/{total_pages}页",
            "━━━━━━━━━━━━━━━",
        ]
        for chapter in chunk:
            lines.append(self.format_chapter_line(chapter, chapter.index))
        lines.append("💡 前方编号为网站话序号，方括号后为漫画自身的章节标题（两者可能不同）")
        next_cmd = ""
        if page < total_pages:
            next_cmd = f"/mwlist {comic.id} {page + 1}"
            lines.append(f"\n下一页：{next_cmd}")
        lines.append(f"💡 下载单话：/mw <章节id>；下载全本：/mw {comic.id}")
        return "\n".join(line for line in lines if line), total_pages, next_cmd

    @staticmethod
    def pick_random(comics: list):
        return random.choice(comics) if comics else None

    @staticmethod
    def friendly_error(exc: Exception, action: str) -> str:
        if isinstance(exc, ManwaError):
            return f"⚠️ {action}失败：{exc}"
        return f"⚠️ {action}失败：{type(exc).__name__}: {exc}"

    @staticmethod
    def view_error(exc: Exception) -> str:
        """对齐 jmv 的详情错误文案。"""
        if isinstance(exc, ManwaError):
            text = str(exc)
            if any(key in text for key in ("未取到", "书号不合法", "HTTP 404")):
                return "❌ 查无此本/话，请检查 ID 是否正确"
            if "源站不可达" in text:
                return (
                    "❌ 网络请求全部失败，可尝试在插件配置中更换域名；"
                    "如已启用代理，请检查 proxy_url 是否可连通\n"
                    f"{text}"
                )
            return f"❌ 查询失败：{text}"
        return f"❌ 查询失败：{type(exc).__name__}: {exc}"

    @staticmethod
    def list_error(exc: Exception, action: str = "获取话列表") -> str:
        """对齐 jmlist 的错误分级文案。"""
        if isinstance(exc, ManwaError):
            text = str(exc)
            if any(key in text for key in ("未取到", "书号不合法", "HTTP 404")):
                return "❌ 查无此本/话，请检查 ID 是否正确"
            if "源站不可达" in text:
                return (
                    "❌ 网络请求全部失败，可尝试在插件配置中更换域名；"
                    "如已启用代理，请检查 proxy_url 是否可连通\n"
                    f"{text}"
                )
            return f"❌ {action}失败：{text}"
        return f"❌ {action}失败：{type(exc).__name__}: {exc}"

    @staticmethod
    def search_error(exc: Exception) -> str:
        """对齐 jms 的搜索错误分级文案。"""
        if isinstance(exc, ManwaError):
            text = str(exc)
            if "源站不可达" in text:
                return (
                    "❌ 网络请求全部失败，可尝试在插件配置中更换域名；"
                    "如已启用代理，请检查 proxy_url 是否可连通\n"
                    f"{text}"
                )
            return f"❌ 搜索失败：{text}"
        return f"❌ 搜索失败：{type(exc).__name__}: {exc}"
