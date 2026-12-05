"""运行期状态：翻页会话、下载任务、进度表、订阅任务。"""

import asyncio
import time
from dataclasses import dataclass, field


@dataclass
class PluginState:
    page_sessions: dict = field(default_factory=dict)
    download_tasks: dict = field(default_factory=dict)
    active_downloads: dict = field(default_factory=dict)  # user_id -> 任务进度快照
    progress: dict = field(default_factory=dict)  # 兼容旧字段
    subscribe_task: asyncio.Task | None = None
    domain_task: asyncio.Task | None = None
    locks: dict = field(default_factory=dict)
    # /mwclean 二次确认：key=(sender, umo, days) -> 截止时间
    pending_cleans: dict = field(default_factory=dict)

    def lock(self, name: str) -> asyncio.Lock:
        if name not in self.locks:
            self.locks[name] = asyncio.Lock()
        return self.locks[name]

    # ---- 下载进度 ----
    def set_progress(self, user_id, **kwargs) -> None:
        item = self.progress.setdefault(str(user_id), {})
        item.update(kwargs)
        item["updated"] = time.time()

    def bump_progress(self, user_id, done: int, total: int) -> None:
        item = self.progress.setdefault(str(user_id), {})
        item["done"] = done
        item["total"] = total
        item["updated"] = time.time()

    def get_progress(self, user_id):
        return self.progress.get(str(user_id))

    def clear_progress(self, user_id) -> None:
        self.progress.pop(str(user_id), None)
