"""缓存维护：磁盘占用统计与图片缓存清理。

清理只删除 `downloads/MW{书号}/` 下的图片，保留 `metadata.json` 和目录，
便于后续 `mwv`/`mwlist` 继续复用已缓存的话页数。
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from astrbot.api import logger

IMAGE_SUFFIXES = {".webp", ".jpg", ".jpeg", ".png", ".gif"}


class MaintenanceService:
    def __init__(self, settings):
        self.settings = settings

    @staticmethod
    def human_size(size) -> str:
        size = float(size or 0)
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if size < 1024 or unit == "TB":
                return f"{size:.1f}{unit}" if unit != "B" else f"{int(size)}B"
            size /= 1024
        return f"{size:.1f}TB"

    @staticmethod
    def _iter_files(root):
        root = Path(root)
        if not root.exists():
            return
        for path in root.rglob("*"):
            try:
                if path.is_file() and not path.is_symlink():
                    yield path
            except OSError:
                continue

    @staticmethod
    def _iter_top_files(root):
        """只统计数据目录顶层文件，避免默认 storage_dir 下重复计算 downloads/zips。"""
        root = Path(root)
        if not root.exists():
            return
        for path in root.iterdir():
            try:
                if path.is_file() and not path.is_symlink():
                    yield path
            except OSError:
                continue

    def _roots(self):
        return (
            ("下载缓存", Path(self.settings.download_dir)),
            ("ZIP 临时", Path(self.settings.zip_dir)),
            ("数据目录", Path(self.settings.data_dir)),
        )

    def disk_report(self):
        """统计下载缓存、ZIP 输出和数据目录的占用。"""
        report = []
        for label, root in self._roots():
            files = 0
            total = 0
            images = 0
            image_bytes = 0
            metadata = 0
            metadata_bytes = 0
            iterator = (
                self._iter_top_files(root)
                if label == "数据目录"
                else self._iter_files(root)
            )
            for path in iterator:
                files += 1
                try:
                    size = path.stat().st_size
                except OSError:
                    continue
                total += size
                if path.suffix.lower() in IMAGE_SUFFIXES:
                    images += 1
                    image_bytes += size
                elif path.name == "metadata.json":
                    metadata += 1
                    metadata_bytes += size
            albums = 0
            if label == "下载缓存" and root.exists():
                try:
                    albums = sum(
                        1 for item in root.iterdir()
                        if item.is_dir() and item.name.startswith("MW")
                    )
                except OSError:
                    albums = 0
            report.append({
                "label": label,
                "root": root,
                "files": files,
                "bytes": total,
                "images": images,
                "image_bytes": image_bytes,
                "metadata": metadata,
                "metadata_bytes": metadata_bytes,
                "albums": albums,
            })

        usage_root = Path(self.settings.download_dir)
        if not usage_root.exists():
            usage_root = Path(self.settings.data_dir)
        usage = shutil.disk_usage(usage_root)
        return report, usage

    def _album_dirs(self):
        """只遍历本插件的 `MW{书号}` 缓存目录，避免误扫共享存储里的其他目录。"""
        root = Path(self.settings.download_dir)
        if not root.exists():
            return
        for album_dir in root.iterdir():
            try:
                if (
                    album_dir.is_dir()
                    and not album_dir.name.startswith(".")
                    and album_dir.name.startswith("MW")
                    and len(album_dir.name) > 2
                ):
                    yield album_dir
            except OSError:
                continue

    @staticmethod
    def _album_id(album_dir: Path) -> str:
        return album_dir.name[2:] if album_dir.name.startswith("MW") else ""

    @staticmethod
    def _cutoff(days):
        if days is None:
            return None
        return time.time() - max(0, int(days)) * 86400

    def scan_clean(self, days, active_album_ids=None):
        """统计可清理图片；days=None 表示全部图片。不删除任何文件。"""
        cutoff = self._cutoff(days)
        active = {str(item) for item in (active_album_ids or set())}
        files = 0
        total = 0
        skipped_active = []
        for album_dir in self._album_dirs():
            album_id = self._album_id(album_dir)
            if album_id and album_id in active:
                skipped_active.append(album_dir.name)
                continue
            for path in album_dir.rglob("*"):
                try:
                    if not path.is_file() or path.is_symlink():
                        continue
                    if path.suffix.lower() not in IMAGE_SUFFIXES:
                        continue
                    if cutoff is not None and path.stat().st_mtime >= cutoff:
                        continue
                    total += path.stat().st_size
                    files += 1
                except OSError:
                    continue
        return {"files": files, "bytes": total, "skipped_active": skipped_active}

    def clean(self, days, active_album_ids=None):
        """删除符合条件的图片文件，保留 metadata.json 和目录。"""
        cutoff = self._cutoff(days)
        active = {str(item) for item in (active_album_ids or set())}
        deleted_files = 0
        deleted_bytes = 0
        failed = 0
        skipped_active = []
        for album_dir in self._album_dirs():
            album_id = self._album_id(album_dir)
            if album_id and album_id in active:
                skipped_active.append(album_dir.name)
                continue
            for path in album_dir.rglob("*"):
                try:
                    if not path.is_file() or path.is_symlink():
                        continue
                    if path.suffix.lower() not in IMAGE_SUFFIXES:
                        continue
                    if cutoff is not None and path.stat().st_mtime >= cutoff:
                        continue
                    size = path.stat().st_size
                    path.unlink()
                    deleted_files += 1
                    deleted_bytes += size
                except OSError as exc:
                    failed += 1
                    logger.warning(f"清理缓存图片失败 {path}: {exc}")
        return {
            "files": deleted_files,
            "bytes": deleted_bytes,
            "failed": failed,
            "skipped_active": skipped_active,
        }
