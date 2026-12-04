"""搜索、标签搜索、随机抽漫。"""

from astrbot.api.event import AstrMessageEvent


class SearchHandler:
    def __init__(self, settings, access, catalog, messaging, pagination):
        self.settings = settings
        self.access = access
        self.catalog = catalog
        self.messaging = messaging
        self.pagination = pagination

    def _args(self, event) -> list[str]:
        return (event.message_str or "").split()

    async def _search(self, event, keyword: str, page: int, title: str, next_prefix: str, tag_mode: bool):
        try:
            if tag_mode:
                comics = await self.catalog.browse(tag=keyword, page=page)
            else:
                comics = await self.catalog.search(keyword, page)
        except Exception as exc:
            yield self.messaging.plain(event, self.catalog.friendly_error(exc, title))
            return

        next_cmd = f"{next_prefix} {keyword} {page + 1}" if comics else ""
        note = "" if tag_mode else "（标题/作者/标签都会命中，未限定字段）"
        text = self.catalog.format_list(title, comics, page, next_cmd, note)
        self.pagination.remember(event, next_cmd, page, bool(next_cmd))
        yield self.messaging.plain(event, text)

    async def site(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        args = self._args(event)
        if len(args) < 2:
            yield self.messaging.plain(
                event,
                "用法：/mws <关键词> [页码]\n"
                "示例：/mws 魔咒\n"
                "      /mws 魔咒 2",
            )
            return
        page = 1
        keyword_parts = args[1:]
        if keyword_parts[-1].isdigit() and len(keyword_parts) > 1:
            page = max(1, int(keyword_parts[-1]))
            keyword_parts = keyword_parts[:-1]
        keyword = " ".join(keyword_parts).strip()
        if not keyword:
            yield self.messaging.plain(event, "关键词不能为空")
            return
        # 纯数字先当书号试一次
        if self.settings.numeric_search_as_album and keyword.isdigit():
            try:
                comic = await self.catalog.detail(keyword)
            except Exception:
                comic = None
            if comic is not None:
                yield self.messaging.plain(event, self.catalog.format_detail(comic))
                return
        async for message in self._search(event, keyword, page, f"搜索：{keyword}", "/mws", False):
            yield message

    async def tag(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        args = self._args(event)
        if len(args) < 2:
            yield self.messaging.plain(
                event,
                "用法：/mwt <标签> [页码]\n"
                "示例：/mwt 热血\n"
                "      /mwt 大女主 2\n"
                "可用标签见 /mwcat",
            )
            return
        page = 1
        parts = args[1:]
        if parts[-1].isdigit() and len(parts) > 1:
            page = max(1, int(parts[-1]))
            parts = parts[:-1]
        tag = " ".join(parts).strip()
        if not tag:
            yield self.messaging.plain(event, "标签不能为空")
            return
        tag = self.messaging.text.restore_tag(tag)
        async for message in self._search(event, tag, page, f"标签：{tag}", "/mwt", True):
            yield message

    async def random(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        args = self._args(event)
        tag = " ".join(args[1:]).strip()
        tag = self.messaging.text.restore_tag(tag)

        import random

        try:
            page = random.randint(1, 5)
            comics = await self.catalog.browse(tag=tag, page=page)
            if not comics:
                comics = await self.catalog.browse(tag=tag, page=1)
        except Exception as exc:
            yield self.messaging.plain(event, self.catalog.friendly_error(exc, "随机抽漫"))
            return

        comic = self.catalog.pick_random(comics)
        if comic is None:
            yield self.messaging.plain(event, "没有抽到漫画，换个标签试试")
            return
        try:
            detail = await self.catalog.detail(comic.id)
            text = "🎲 抽到了！\n\n" + self.catalog.format_detail(detail)
        except Exception:
            text = (
                f"🎲 抽到了！\n\n📖 {comic.title}\n🆔 /book/{comic.id}\n\n"
                f"发 /mwd {comic.id} 看详情"
            )
        yield self.messaging.plain(event, text)
