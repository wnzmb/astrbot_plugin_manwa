"""文件配额：日/小时两个窗口的本地计数，0 表示不限制。"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path


class QuotaService:
    def __init__(self, settings):
        self.settings = settings
        self.path: Path = settings.data_dir / "quota.json"
        self._lock = threading.Lock()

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

    def remaining(self) -> tuple[int, int]:
        """返回 (今日剩余, 本小时剩余)，-1 表示不限制。"""
        data = self._load()
        day_key, hour_key = self._keys()
        day_used = data.get("day", {}).get(day_key, 0)
        hour_used = data.get("hour", {}).get(hour_key, 0)
        day_left = -1 if self.settings.daily_file_limit <= 0 else max(0, self.settings.daily_file_limit - day_used)
        hour_left = -1 if self.settings.hourly_file_limit <= 0 else max(0, self.settings.hourly_file_limit - hour_used)
        return day_left, hour_left

    def consume(self, count: int = 1) -> tuple[bool, str]:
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
            # 只保留最近两天，避免文件无限增长
            for bucket in ("day", "hour"):
                keep = 24 if bucket == "hour" else 2
                for key in list(data.get(bucket, {}).keys())[:-keep]:
                    data[bucket].pop(key, None)
            self._save(data)
            return True, ""
