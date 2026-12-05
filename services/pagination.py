"""翻页会话：按 (umo, sender) 隔离，带超时。"""

import time


class PageEventProxy:
    """给 /mwnext 复用原事件，只替换 message_str。"""

    def __init__(self, event, message_str):
        object.__setattr__(self, "_event", event)
        object.__setattr__(self, "message_str", message_str)

    def get_message_str(self):
        return self.message_str

    def __getattr__(self, name):
        return getattr(self._event, name)


class PageSessionService:
    ROUTES = {
        "mws": "mw_search",
        "mwt": "mw_search_tag",
        "mwcat": "mw_category",
        "mwrank": "mw_ranking",
        "mwlist": "mw_chapter_list",
        "mwhis": "mw_history",
    }

    def __init__(self, settings, state):
        self.settings = settings
        self.state = state

    @staticmethod
    def key(event):
        umo = getattr(event, "unified_msg_origin", "") or ""
        return (str(umo), str(event.get_sender_id()))

    def remember(self, event, next_command, page: int, has_next: bool, total_pages=None):
        # 最后一页也要保留会话，便于 /mwnext 区分“没有列表”和“已经是最后一页”。
        next_command = str(next_command or "").strip()
        if self.settings.page_turn_timeout <= 0 or (has_next and not next_command):
            return
        now = time.monotonic()
        for key, session in list(self.state.page_sessions.items()):
            if now > session.get("expires_at", 0):
                self.state.page_sessions.pop(key, None)
        self.state.page_sessions[self.key(event)] = {
            "next_command": next_command if has_next else "",
            "page": page,
            "total_pages": total_pages,
            "at_last_page": not has_next,
            "expires_at": now + self.settings.page_turn_timeout,
        }

    def get(self, event):
        key = self.key(event)
        session = self.state.page_sessions.get(key)
        if not session:
            return None
        if time.monotonic() > session.get("expires_at", 0):
            self.state.page_sessions.pop(key, None)
            return None
        return session

    def clear(self, event):
        self.state.page_sessions.pop(self.key(event), None)

    @staticmethod
    def handler_name(command: str):
        command = str(command or "").strip().lstrip("/").lower()
        return PageSessionService.ROUTES.get(command)
