"""业务层：搜索/分类/详情/话列表/排行榜的取数与文案格式化。"""

from __future__ import annotations

import asyncio
import random
import re

from astrbot.api import logger

from ..core.client import ManwaError
from ..core.config import AREA_OPTIONS, END_OPTIONS, GENDER_OPTIONS, SORT_OPTIONS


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
        comics = await self.client.search(keyword, page)
        return comics

    async def browse(
        self,
        tag: str = "",
        gender: str = "全部",
        area: str = "全部",
        end: str = "全部",
        sort: str = "最新",
        page: int = 1,
    ):
        comics = await self.client.browse(
            tag=tag or "",
            gender=GENDER_OPTIONS.get(gender, "-1"),
            area=AREA_OPTIONS.get(area, ""),
            end=END_OPTIONS.get(end, ""),
            sort=SORT_OPTIONS.get(sort, "-1"),
            page=page,
        )
        return comics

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
        raw_title = self.text.safe_text(getattr(chapter, "title", "") or "")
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

    def format_detail(self, comic) -> str:
        safe_title = self.text.safe_text(comic.title, self.settings.convert_title)
        lines = [f"📖 {safe_title}", f"🆔 MW{comic.id}"]
        if comic.author:
            lines.append(f"✍️ 作者：{self.text.safe_text(comic.author)}")
        meta = []
        if comic.status:
            meta.append(comic.status)
        if comic.region:
            meta.append(comic.region)
        if comic.kind:
            meta.append(comic.kind)
        if meta:
            lines.append("🏷️ " + " / ".join(meta))
        if comic.tags:
            tags = [self.text.safe_text(tag) for tag in comic.tags[:12]]
            lines.append("🔖 " + "、".join(tags))
        if comic.update_time:
            lines.append(f"🕒 更新：{comic.update_time}")
        lines.append(f"📄 共 {comic.chapter_count} 话")
        if comic.chapters:
            lines.append("")
            lines.append(f"📑 前 {min(10, len(comic.chapters))} 话：")
            for chapter in comic.chapters[:10]:
                lines.append("   " + self.format_chapter_line(chapter, chapter.index))
            if len(comic.chapters) > 10:
                lines.append(f"   … 共 {len(comic.chapters)} 话（全部：/mwlist {comic.id}）")
            lines.append("   💡 页数按需抓取，抓过的会记进 metadata，下次不再请求")
        if comic.description:
            desc = self.text.safe_text(comic.description)
            lines.append("")
            lines.append(desc[:300] + ("…" if len(desc) > 300 else ""))
        lines.append("")
        lines.append(f"话列表：/mwlist {comic.id}")
        lines.append(f"下载整本：/mw {comic.id}")
        return "\n".join(lines)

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
            next_cmd = f"/mwrank {section.get('type')} {page + 1}"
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
        lines = [f"📄 {self.text.safe_text(comic.title)} · 话列表 第 {page}/{total_pages} 页"]
        for chapter in chunk:
            lines.append(self.format_chapter_line(chapter, chapter.index))
        lines.append("")
        lines.append("💡 页数按需抓取，抓过的会记进 metadata，下次不再请求")
        lines.append(f"下载整本：/mw {comic.id}")
        lines.append(f"下载指定话：/mw {comic.id} -c {chunk[0].index}-{chunk[-1].index}" if chunk else "")
        next_cmd = ""
        if page < total_pages:
            next_cmd = f"/mwlist {comic.id} {page + 1}"
            lines.append(f"下一页：{next_cmd}（或发「下页」）")
        return "\n".join(line for line in lines if line), total_pages, next_cmd

    @staticmethod
    def pick_random(comics: list):
        return random.choice(comics) if comics else None

    @staticmethod
    def friendly_error(exc: Exception, action: str) -> str:
        if isinstance(exc, ManwaError):
            return f"⚠️ {action}失败：{exc}"
        return f"⚠️ {action}失败：{type(exc).__name__}: {exc}"
