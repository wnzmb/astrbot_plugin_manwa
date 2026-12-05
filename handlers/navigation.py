"""翻页：/mwnext 与「下一页/下页」关键词。"""

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent

from ..services.pagination import PageEventProxy


class NavigationHandler:
    NO_SESSION_TEXT = (
        "当前没有可翻页的列表，或已超时。请先使用 /mwlist、/mwhis、"
        "/mwcat、/mwrank 或搜索命令。"
    )

    def __init__(self, access, pagination, messaging, routes: dict):
        self.access = access
        self.pagination = pagination
        self.messaging = messaging
        self.routes = routes

    async def follow(self, event, session):
        next_command = str(session.get("next_command", "") or "")
        parts = next_command.strip().split()
        if not parts:
            return
        command = parts[0].lstrip("/").lower()
        handler_name = self.pagination.handler_name(command)
        handler = self.routes.get(handler_name) if handler_name else None
        if handler is None:
            return
        proxy = PageEventProxy(event, next_command)
        try:
            async for message in handler(proxy):
                yield message
        except Exception as exc:
            logger.exception(f"翻页路由 {next_command} 失败")
            yield self.messaging.plain(event, f"❌ 翻页失败，请重新发起列表命令（{type(exc).__name__}）")

    async def next(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return

        session = self.pagination.get(event)
        if session is None:
            yield self.messaging.plain(event, self.NO_SESSION_TEXT)
            return
        if session.get("at_last_page"):
            self.pagination.clear(event)
            yield self.messaging.plain(event, "已经是最后一页了")
            return

        # 和 jmnext 一样先清会话：下一页请求期间再发 /mwnext 不会重复翻同一页。
        self.pagination.clear(event)
        async for message in self.follow(event, session):
            yield message

    async def next_keyword(self, event: AstrMessageEvent):
        """有效期内发送“下一页/下页”自动翻页；无会话/无权限时静默。"""
        if not self.access.check_permission(event):
            return

        session = self.pagination.get(event)
        if session is None:
            return
        if session.get("at_last_page"):
            self.pagination.clear(event)
            yield self.messaging.plain(event, "已经是最后一页了")
            return

        self.pagination.clear(event)
        async for message in self.follow(event, session):
            yield message

