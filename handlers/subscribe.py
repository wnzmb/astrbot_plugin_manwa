"""订阅：/mwsub 增删查。"""

from astrbot.api.event import AstrMessageEvent

from ..services.subscriptions import SubscriptionError, SubscriptionService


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
            if len(args) != 2:
                yield self.messaging.plain(
                    event, "用法：/mwsub del <书号>\n示例：/mwsub del 5203"
                )
                return
            yield self.messaging.plain(
                event, await self.subscriptions.remove(umo, args[1])
            )
            return
        if len(args) == 2 and args[1].lower() in del_words:
            # 容忍 /mwsub <书号> del 这种词序
            yield self.messaging.plain(
                event, await self.subscriptions.remove(umo, args[0])
            )
            return
        if action in ("list", "ls", "列表"):
            yield self.messaging.plain(event, self.subscriptions.list_text(umo))
            return
        if len(args) != 1:
            yield self.messaging.plain(
                event,
                "用法：\n"
                "  /mwsub <书号>        订阅更新（示例：/mwsub 5203）\n"
                "  /mwsub list          查看当前会话订阅\n"
                "  /mwsub del <书号>    取消订阅（示例：/mwsub del 5203）",
            )
            return
        prefix, book_id = SubscriptionService.normalize_target(args[0])
        if prefix != "p" and book_id:
            yield self.messaging.plain(event, f"🔔 正在读取 MW{book_id} 的话信息...")
        try:
            text = await self.subscriptions.add(umo, args[0])
        except SubscriptionError as exc:
            yield self.messaging.plain(event, str(exc))
            return
        except Exception as exc:
            yield self.messaging.plain(event, self.subscriptions.error_text(exc))
            return
        yield self.messaging.plain(event, text)
