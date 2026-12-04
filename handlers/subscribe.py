"""订阅：/mwsub 增删查。"""

from astrbot.api.event import AstrMessageEvent


class SubscribeHandler:
    def __init__(self, access, subscriptions, messaging):
        self.access = access
        self.subscriptions = subscriptions
        self.messaging = messaging

    async def subscribe(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        args = (event.message_str or "").split()[1:]
        umo = event.unified_msg_origin

        if not args:
            yield self.messaging.plain(event, self.subscriptions.list_text(umo))
            return

        action = args[0].lower()
        del_words = ("del", "remove", "rm", "取消")
        if action in del_words:
            if len(args) < 2:
                yield self.messaging.plain(event, "用法：/mwsub del <书号>")
                return
            yield self.messaging.plain(
                event, await self.subscriptions.remove(umo, args[1])
            )
            return
        if len(args) >= 2 and any(token.lower() in del_words for token in args[1:]):
            # 容忍 /mwsub <书号> del 这种词序
            yield self.messaging.plain(
                event, await self.subscriptions.remove(umo, args[0])
            )
            return
        if action in ("list", "ls", "列表"):
            yield self.messaging.plain(event, self.subscriptions.list_text(umo))
            return
        try:
            text = await self.subscriptions.add(umo, args[0])
        except Exception as exc:
            yield self.messaging.plain(event, f"⚠️ 订阅失败：{exc}")
            return
        yield self.messaging.plain(event, text)
