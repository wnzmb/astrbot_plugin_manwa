"""翻页：/mwnext 与「下一页/下页」关键词。"""

from astrbot.api.event import AstrMessageEvent

from ..services.pagination import PageEventProxy


class NavigationHandler:
    def __init__(self, access, pagination, messaging, routes: dict):
        self.access = access
        self.pagination = pagination
        self.messaging = messaging
        self.routes = routes

    async def next(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return

        session = self.pagination.get(event)
        if not session or not session.get("next_command"):
            if session and session.get("at_last_page"):
                yield self.messaging.plain(event, "已经是最后一页了")
            else:
                yield self.messaging.plain(event, "没有可以翻页的列表了（或会话已超时）")
            self.pagination.clear(event)
            return

        command = session["next_command"]
        handler_name = self.pagination.handler_name(command.split()[0].lstrip("/"))
        handler = self.routes.get(handler_name or "")
        if handler is None:
            yield self.messaging.plain(event, "⚠️ 这一页已经翻不了，请重新发命令")
            return

        proxy = PageEventProxy(event, command)
        async for message in handler(proxy):
            yield message

    async def next_keyword(self, event: AstrMessageEvent):
        session = self.pagination.get(event)
        if not session or not session.get("next_command"):
            return
        async for message in self.next(event):
            yield message
