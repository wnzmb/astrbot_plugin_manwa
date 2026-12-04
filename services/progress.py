"""当前下载任务登记：供 /mwnow 与 /mwstop 查询/清理（对齐 jmcomic）。"""

from __future__ import annotations

import time


class ActiveDownloadService:
    def __init__(self, state):
        self.state = state

    def set_active(self, user_id, task, book_id="", title="", total=0) -> None:
        self.state.active_downloads[str(user_id)] = {
            "task": task,
            "book_id": str(book_id or ""),
            "title": str(title or ""),
            "done": 0,
            "total": max(0, int(total or 0)),
            "chapters_done": 0,
            "chapters_total": 0,
            "stage": "downloading",
            "updated": time.monotonic(),
        }

    def update(self, user_id, **kwargs) -> None:
        state = self.state.active_downloads.get(str(user_id))
        if not state:
            return
        state.update(kwargs)
        state["updated"] = time.monotonic()

    def clear(self, user_id, task=None) -> None:
        user_id = str(user_id)
        state = self.state.active_downloads.get(user_id)
        if state and (task is None or state.get("task") is task):
            self.state.active_downloads.pop(user_id, None)

    def tasks(self, user_id) -> list:
        return [
            task
            for task in self.state.download_tasks.get(str(user_id), set())
            if not task.done()
        ]

    def all_tasks(self):
        groups = []
        for user_id in list(self.state.download_tasks.keys()):
            tasks = self.tasks(user_id)
            if tasks:
                groups.append((user_id, tasks))
        return groups

    def iter_active(self):
        for user_id in list(self.state.active_downloads.keys()):
            state = self.get_active(user_id)
            if state:
                yield user_id, state

    def get_active(self, user_id):
        state = self.state.active_downloads.get(str(user_id))
        if not state:
            return None
        task = state.get("task")
        if task is not None:
            try:
                if task.done():
                    self.state.active_downloads.pop(str(user_id), None)
                    return None
            except Exception:
                pass
        return state
