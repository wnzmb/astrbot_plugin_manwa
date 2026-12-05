"""下载历史：按用户存 JSON，保留条数可配。"""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path

from astrbot.api import logger


class HistoryService:
    def __init__(self, settings):
        self.settings = settings
        self.path: Path = settings.data_dir / "history.json"
        self._lock = threading.Lock()

    def _load(self) -> dict:
        try:
            if self.path.exists():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
        return {}

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.path)

    def add(self, user_id, item: dict) -> int:
        with self._lock:
            data = self._load()
            key = str(user_id)
            current = data.get(key)
            if not isinstance(current, list):
                # 损坏/旧格式条目不能直接 .insert；重置为该用户的新列表。
                if current is not None:
                    logger.warning(f"历史条目格式异常，已重置：{key}")
                current = []
            current.insert(0, item)
            if self.settings.history_max > 0:
                current = current[: self.settings.history_max]
            data[key] = current
            self._save(data)
            return len(current)

    @staticmethod
    def _dict_items(items) -> list[dict]:
        """历史条目必须是 dict；容器/条目级损坏都归一掉，避免 handler 调 .get 崩溃。"""
        if not isinstance(items, list):
            return []
        return [item for item in items if isinstance(item, dict)]

    def list(self, user_id) -> list[dict]:
        items = self._load().get(str(user_id), [])
        clean = self._dict_items(items)
        if not isinstance(items, list):
            logger.warning(f"历史条目格式异常，按空列表处理：{user_id}")
        elif len(clean) != len(items):
            logger.warning(f"历史条目含非 dict 项，已忽略 {len(items) - len(clean)} 条：{user_id}")
        return clean

    def load(self) -> dict:
        """返回完整 history.json，供管理员 /mwhis -all 使用。

        损坏的用户条目统一归一成只含 dict 的列表，避免 handler 对 dict/str 做切片或 .get。
        """
        data = self._load()
        return {str(key): self._dict_items(value) for key, value in data.items()}

    def clear(self, user_id) -> None:
        with self._lock:
            data = self._load()
            data.pop(str(user_id), None)
            self._save(data)

    # history.json 变大后，全量读写不能阻塞事件循环。
    async def load_async(self) -> dict:
        return await asyncio.to_thread(self.load)

    async def list_async(self, user_id) -> list[dict]:
        return await asyncio.to_thread(self.list, user_id)

    async def clear_async(self, user_id) -> None:
        await asyncio.to_thread(self.clear, user_id)
