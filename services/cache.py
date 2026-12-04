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
        existing = self.load_meta(comic.id) or {}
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
            # 话页数缓存（服务端总页数），判断半成品缓存时不需要再请求详情
            "chapter_pages": existing.get("chapter_pages", {}),
        }
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)

    def chapter_page_count(self, book_id: str, chapter_id: str) -> int:
        data = self.load_meta(book_id) or {}
        item = (data.get("chapter_pages") or {}).get(str(chapter_id)) or {}
        try:
            return int(item.get("page_count") or 0)
        except (TypeError, ValueError):
            return 0

    def read_chapter_pages(self, book_id: str) -> dict[str, int]:
        """一次读出整本的 {章节id: 页数}，给列表补页数用。"""
        data = self.load_meta(book_id) or {}
        result: dict[str, int] = {}
        for chapter_id, item in (data.get("chapter_pages") or {}).items():
            if not isinstance(item, dict):
                continue
            try:
                count = int(item.get("page_count") or 0)
            except (TypeError, ValueError):
                count = 0
            if count > 0:
                result[str(chapter_id)] = count
        return result

    def set_chapter_page_counts(self, book_id: str, items: dict) -> None:
        """批量写页数：{章节id: (话序号, 页数)}，一次落盘。"""
        if not items:
            return
        path = self.meta_path(book_id)
        data = self.load_meta(book_id) or {"id": str(book_id), "chapters": []}
        pages = data.setdefault("chapter_pages", {})
        for chapter_id, payload in items.items():
            try:
                index, count = payload
                count = int(count)
            except (TypeError, ValueError):
                continue
            if count <= 0:
                continue
            pages[str(chapter_id)] = {"index": int(index), "page_count": count}
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)

    def load_meta(self, book_id: str) -> dict | None:
        path = self.meta_path(book_id)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def set_chapter_page_count(self, book_id: str, chapter_id: str, index: int,
                               page_count: int) -> None:
        path = self.meta_path(book_id)
        data = self.load_meta(book_id) or {"id": str(book_id), "chapters": []}
        pages = data.setdefault("chapter_pages", {})
        pages[str(chapter_id)] = {
            "index": int(index),
            "page_count": int(page_count),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)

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

    def chapter_image_paths(self, book_id: str, chapter_id: str, index: int) -> list[Path]:
        return self.images(self.chapter_dir(book_id, chapter_id, index))

    def comic_has_images(self, book_id: str) -> bool:
        folder = self.comic_dir(book_id)
        if not folder.exists():
            return False
        return any(
            path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
            for path in folder.rglob("*")
        )

    def chapter_complete(self, book_id: str, chapter_id: str, index: int,
                        max_page: int | None = None) -> bool:
        """章节缓存是否够用。

        expected 取 metadata 里记录的服务端页数；未知时只要缓存非空就算完整
        （和 jmcomic 一致）。max_page 用于页段请求：只缓存了 1..N 的前缀。
        """
        files = self.chapter_image_paths(book_id, chapter_id, index)
        actual = len(files)
        if actual <= 0:
            return False
        expected = self.chapter_page_count(book_id, chapter_id)
        if max_page:
            target = min(int(max_page), expected) if expected > 0 else int(max_page)
            return actual >= target
        if expected <= 0:
            return True
        return actual >= expected

    def comic_cache_complete(self, comic, chapters) -> bool:
        return all(
            self.chapter_complete(comic.id, chapter.id, chapter.index)
            for chapter in (chapters or [])
        )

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
