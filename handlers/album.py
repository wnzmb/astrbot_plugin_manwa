"""详情与话列表。"""

from astrbot.api.event import AstrMessageEvent


class AlbumHandler:
    def __init__(self, settings, access, catalog, messaging, pagination):
        self.settings = settings
        self.access = access
        self.catalog = catalog
        self.messaging = messaging
        self.pagination = pagination

    async def view(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        args = (event.message_str or "").split()
        if len(args) < 2:
            yield self.messaging.plain(event, "用法：/mwv <漫画ID>\n示例：/mwv 552481")
            return
        try:
            comic = await self.catalog.detail(args[1])
        except Exception as exc:
            yield self.messaging.plain(event, self.catalog.friendly_error(exc, "查详情"))
            return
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
        try:
            comic = await self.catalog.detail(args[1])
        except Exception as exc:
            yield self.messaging.plain(event, self.catalog.friendly_error(exc, "取话列表"))
            return
        text, _total_pages, next_cmd = self.catalog.chapter_page(comic, page)
        self.pagination.remember(event, next_cmd, page, bool(next_cmd))
        yield self.messaging.plain(event, text)
