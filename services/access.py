"""访问控制：群开关、群白名单、管理员判断。"""

_MISSING = object()


def _group_id(event):
    """取群号；平台事件缺方法/抛异常时返回哨兵，由调用方 fail-closed。"""
    getter = getattr(event, "get_group_id", None)
    if getter is None:
        return _MISSING
    try:
        return getter()
    except Exception:
        return _MISSING


class AccessService:
    def __init__(self, settings):
        self.settings = settings

    def check_permission(self, event) -> bool:
        group_id = _group_id(event)
        if group_id is _MISSING:
            # 无法判断会话类型时不放行，避免群聊白名单被绕过。
            return False
        if not group_id:
            return True
        if not self.settings.allow_group:
            return False
        if self.settings.enabled_groups and str(group_id) not in self.settings.enabled_groups:
            return False
        return True

    def permission_denied_text(self, event) -> str:
        group_id = _group_id(event)
        if group_id is _MISSING:
            return "⚠️ 无法确认当前会话类型，请私聊使用"
        if group_id and not self.settings.allow_group:
            return "本插件已关闭群聊使用，请私聊使用"
        return (
            "本群不在插件群白名单中，请私聊使用，"
            "或让管理员把本群号加入 enabled_groups（示例：enabled_groups=123456789）"
        )

    def is_admin(self, event) -> bool:
        """AstrBot 全局 admins_id 已把 event.role 设为 admin，插件不单独维护管理员账号。"""
        if hasattr(event, "is_admin"):
            try:
                return bool(event.is_admin())
            except Exception:
                pass
        return getattr(event, "role", "") == "admin"
