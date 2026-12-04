"""访问控制：群开关、群白名单、管理员判断。"""


class AccessService:
    def __init__(self, settings):
        self.settings = settings

    def check_permission(self, event) -> bool:
        group_id = event.get_group_id()
        if not group_id:
            return True
        if not self.settings.allow_group:
            return False
        if self.settings.enabled_groups and str(group_id) not in self.settings.enabled_groups:
            return False
        return True

    def permission_denied_text(self, event) -> str:
        group_id = event.get_group_id()
        if group_id and not self.settings.allow_group:
            return "本插件已关闭群聊使用，请私聊使用"
        return (
            "本群不在插件群白名单中，请私聊使用，"
            "或让管理员把本群号加入 enabled_groups"
        )

    def is_admin(self, event) -> bool:
        """AstrBot 全局 admins_id 已把 event.role 设为 admin，插件不单独维护管理员账号。"""
        if hasattr(event, "is_admin"):
            try:
                return bool(event.is_admin())
            except Exception:
                pass
        return getattr(event, "role", "") == "admin"
