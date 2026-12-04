"""详情与话列表。"""

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent


class AlbumHandler:
    def __init__(self, settings, access, catalog, client, messaging, pagination):
        self.settings = settings
        self.access = access
        self.catalog = catalog
        self.client = client
        self.messaging = messaging
        self.pagination = pagination

    async def _chapter_hint(self, raw: str) -> str:
        """把“章节 ID 当成书号”的误用讲清楚，并给出所属漫画。"""
        if not raw.isdigit() or self.client is None:
            return ""
        try:
            context = await self.client.chapter_context(raw)
        except Exception:
            return ""
        book_id = context.get("book_id") or ""
        if not book_id:
            return ""
        chapter_title = context.get("chapter_title") or ""
        index = context.get("chapter_index") or 0
        title = context.get("title") or ""
        lines = [
            f"❌ MW{raw} 是章节ID，不是漫画ID（/book/{raw} 本身是 200 的空壳页，"
            "所以之前提示“可能已下架”是误报）",
        ]
        if title:
            lines.append(f"📖 所属漫画：{title}（MW{book_id}）")
        if index:
            label = f"第{index}话"
            lines.append(f"📄 该话：{label} {chapter_title}".rstrip())
        lines.append(f"👉 看漫画详情：/mwv {book_id}")
        lines.append(f"👉 只下这一话：/mw {raw}")
        return "\n".join(lines)

    async def view(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        args = (event.message_str or "").split()
        if len(args) < 2:
            yield self.messaging.plain(event, "用法：/mwv <漫画ID>\n示例：/mwv 552481")
            return
        raw = args[1]
        try:
            comic = await self.catalog.detail(raw)
        except Exception as exc:
            hint = await self._chapter_hint(raw)
            yield self.messaging.plain(event, hint or self.catalog.friendly_error(exc, "查详情"))
            return

        # 和 jmcomic 的 jmv 一致：只为前 10 话补页数，结果写 metadata 复用
        try:
            await self.catalog.enrich_chapter_pages(comic, comic.chapters[:10], start_index=1)
            self.catalog.schedule_page_prefetch(comic, comic.chapters, 10, 10)
        except Exception as exc:
            logger.warning(f"补齐话页数失败: {exc}")

        yield self.messaging.plain(event, self.catalog.format_detail(comic))

    async def chapter_list(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        args = (event.message_str or "").split()
        if len(args) < 2:
            yield self.messaging.plain(event, "用法：/mwlist <书号> [页码]")
            return
        page = 1
        if len(args) >= 3 and args[2].isdigit():
            page = max(1, int(args[2]))
        raw = args[1]
        try:
            comic = await self.catalog.detail(raw)
        except Exception as exc:
            hint = await self._chapter_hint(raw)
            yield self.messaging.plain(event, hint or self.catalog.friendly_error(exc, "取话列表"))
            return

        per_page = max(1, int(self.settings.per_page))
        total_pages = max(1, (comic.chapter_count + per_page - 1) // per_page)
        page = min(max(1, page), total_pages)
        start = (page - 1) * per_page
        chunk = comic.chapters[start:start + per_page]
        try:
            await self.catalog.enrich_chapter_pages(comic, chunk, start_index=start + 1)
            self.catalog.schedule_page_prefetch(comic, comic.chapters, start + per_page, per_page)
        except Exception as exc:
            logger.warning(f"补齐话页数失败: {exc}")

        text, _total_pages, next_cmd = self.catalog.chapter_page(comic, page)
        self.pagination.remember(event, next_cmd, page, bool(next_cmd))
        yield self.messaging.plain(event, text)
