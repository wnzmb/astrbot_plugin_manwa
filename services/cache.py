"""图片缓存：按 书号/话 落盘，metadata.json 记录标题信息。

目录结构（和 jmcomic 插件的思路一致，避免长标题撑爆 Windows 路径）：
  downloads/MW{book_id}/P{chapter_id}_第{index}话/001.webp
  downloads/MW{book_id}/metadata.json
"""

from __future__ import annotations

import json
from pathlib import Path

IMAGE_SUFFIXES = {".webp", ".jpg", ".jpeg", ".png", ".gif"}


class CacheService:
    def __init__(self, settings):
        self.settings = settings

    def comic_dir(self, book_id: str) -> Path:
        return self.settings.download_dir / f"MW{book_id}"

    def chapter_dir(self, book_id: str, chapter_id: str, index: int) -> Path:
        return self.comic_dir(book_id) / f"P{chapter_id}_第{index}话"

    def meta_path(self, book_id: str) -> Path:
        return self.comic_dir(book_id) / "metadata.json"

    def save_meta(self, comic) -> None:
        path = self.meta_path(comic.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "id": comic.id,
            "title": comic.title,
            "author": comic.author,
            "status": comic.status,
            "region": comic.region,
            "kind": comic.kind,
            "description": comic.description,
            "update_time": comic.update_time,
            "tags": comic.tags,
            "chapters": [
                {"id": chapter.id, "index": chapter.index, "title": chapter.title}
                for chapter in comic.chapters
            ],
        }
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)

    def load_meta(self, book_id: str) -> dict | None:
        path = self.meta_path(book_id)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    @staticmethod
    def images(chapter_dir: Path) -> list[Path]:
        if not chapter_dir.exists():
            return []
        files = [
            path
            for path in chapter_dir.iterdir()
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
        ]
        return sorted(files, key=lambda path: path.name)

    def chapter_cached(self, book_id: str, chapter_id: str, index: int) -> bool:
        return len(self.images(self.chapter_dir(book_id, chapter_id, index))) > 0

    def clear_comic(self, book_id: str) -> int:
        """删除一本的图片缓存，返回删除的文件数。"""
        import shutil

        target = self.comic_dir(book_id)
        if not target.exists():
            return 0
        count = sum(1 for path in target.rglob("*") if path.is_file())
        shutil.rmtree(target, ignore_errors=True)
        return count
