"""文件发送限额：日/小时两个窗口的本地计数，0 表示不限制。

对齐 jmcomic 的 `services/quota.py`：除了发送前 consume，还提供
- `file_quota()`：今日/最近 1 小时已发数与剩余额度；
- `quota_reached()` / `block_text()`：打包前预检，超限时给续传提示；
- `status_text()`：下载收尾汇总里的一行额度状态；
- `*_async()`：文件很小但每发一个都会读写一次，统一挪到线程里。
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path


class QuotaService:
    def __init__(self, settings):
        self.settings = settings
        self.path: Path = settings.data_dir / "quota.json"
        self._lock = threading.Lock()

    # ---------------- 存储 ----------------
    def _load(self) -> dict:
        try:
            if self.path.exists():
                return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            pass
        return {}

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        temp.replace(self.path)

    @staticmethod
    def _keys() -> tuple[str, str]:
        now = time.localtime()
        return time.strftime("%Y-%m-%d", now), time.strftime("%Y-%m-%d %H", now)

    def _trim(self, data: dict) -> None:
        for bucket, keep in (("day", 2), ("hour", 24)):
            keys = list(data.get(bucket, {}).keys())
            for key in keys[:-keep]:
                data[bucket].pop(key, None)

    # ---------------- 查询 ----------------
    def remaining(self) -> tuple[int, int]:
        """返回 (今日剩余, 本小时剩余)，-1 表示不限制。"""
        data = self._load()
        day_key, hour_key = self._keys()
        day_used = data.get("day", {}).get(day_key, 0)
        hour_used = data.get("hour", {}).get(hour_key, 0)
        day_left = -1 if self.settings.daily_file_limit <= 0 else max(0, self.settings.daily_file_limit - day_used)
        hour_left = -1 if self.settings.hourly_file_limit <= 0 else max(0, self.settings.hourly_file_limit - hour_used)
        return day_left, hour_left

    def file_quota(self) -> dict:
        data = self._load()
        day_key, hour_key = self._keys()
        day_count = int(data.get("day", {}).get(day_key, 0) or 0)
        hour_count = int(data.get("hour", {}).get(hour_key, 0) or 0)
        return {
            "day_count": day_count,
            "day_remaining": (
                None if self.settings.daily_file_limit <= 0
                else max(0, self.settings.daily_file_limit - day_count)
            ),
            "hour_count": hour_count,
            "hour_remaining": (
                None if self.settings.hourly_file_limit <= 0
                else max(0, self.settings.hourly_file_limit - hour_count)
            ),
        }

    @staticmethod
    def quota_reached(quota: dict) -> bool:
        return any(
            quota.get(key) is not None and quota[key] <= 0
            for key in ("day_remaining", "hour_remaining")
        )

    @staticmethod
    def quota_display(count: int, limit: int) -> str:
        return f"{count}/不限" if limit <= 0 else f"{count}/{limit}"

    def status_text(self) -> str:
        quota = self.file_quota()
        return (
            f"今日文件 {self.quota_display(quota['day_count'], self.settings.daily_file_limit)}，"
            f"最近1小时 {self.quota_display(quota['hour_count'], self.settings.hourly_file_limit)}"
        )

    def block_text(self, remaining_files: int = 0) -> str:
        quota = self.file_quota()
        if quota["day_remaining"] is not None and quota["day_remaining"] <= 0:
            return (
                f"⏳ 今日文件发送额度已用完（{quota['day_count']}/{self.settings.daily_file_limit}）。\n"
                f"剩余 {remaining_files} 个文件未发送，请明天再试。\n"
                "已下载的图片会保留缓存，重新执行命令不会重新下载。"
            )
        if quota["hour_remaining"] is not None and quota["hour_remaining"] <= 0:
            return (
                f"⏳ 最近1小时文件发送额度已用完（{quota['hour_count']}/{self.settings.hourly_file_limit}）。\n"
                f"剩余 {remaining_files} 个文件未发送，请至少等待约 1 小时后再试。\n"
                "已下载的图片会保留缓存，重新执行命令不会重新下载。"
            )
        return ""

    # ---------------- 写入 ----------------
    def record_file_send(self, count: int = 1) -> None:
        with self._lock:
            data = self._load()
            day_key, hour_key = self._keys()
            data.setdefault("day", {})[day_key] = data.get("day", {}).get(day_key, 0) + max(0, count)
            data.setdefault("hour", {})[hour_key] = data.get("hour", {}).get(hour_key, 0) + max(0, count)
            self._trim(data)
            self._save(data)

    def consume(self, count: int = 1) -> tuple[bool, str]:
        """兼容旧调用：发送前扣额度。"""
        with self._lock:
            data = self._load()
            day_key, hour_key = self._keys()
            day_used = data.setdefault("day", {}).get(day_key, 0)
            hour_used = data.setdefault("hour", {}).get(hour_key, 0)
            if self.settings.daily_file_limit > 0 and day_used + count > self.settings.daily_file_limit:
                return False, f"已达到每日文件上限 {self.settings.daily_file_limit} 个"
            if self.settings.hourly_file_limit > 0 and hour_used + count > self.settings.hourly_file_limit:
                return False, f"已达到每小时文件上限 {self.settings.hourly_file_limit} 个"
            data["day"][day_key] = day_used + count
            data["hour"][hour_key] = hour_used + count
            self._trim(data)
            self._save(data)
            return True, ""

    def release(self, count: int = 1) -> None:
        """释放已扣减但最终没有发送的额度（例如打包失败/取消）。"""
        count = max(0, int(count))
        if count <= 0:
            return
        with self._lock:
            data = self._load()
            day_key, hour_key = self._keys()
            day_used = data.get("day", {}).get(day_key, 0)
            hour_used = data.get("hour", {}).get(hour_key, 0)
            data.setdefault("day", {})[day_key] = max(0, int(day_used or 0) - count)
            data.setdefault("hour", {})[hour_key] = max(0, int(hour_used or 0) - count)
            self._trim(data)
            self._save(data)

    # ---------------- asyncio 包装 ----------------
    async def file_quota_async(self) -> dict:
        return await asyncio.to_thread(self.file_quota)

    async def record_file_send_async(self, count: int = 1) -> None:
        await asyncio.to_thread(self.record_file_send, count)

    async def consume_async(self, count: int = 1) -> tuple[bool, str]:
        return await asyncio.to_thread(self.consume, count)

    async def release_async(self, count: int = 1) -> None:
        await asyncio.to_thread(self.release, count)

    async def status_text_async(self) -> str:
        return await asyncio.to_thread(self.status_text)
