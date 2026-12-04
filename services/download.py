"""下载编排：话选择、页段解析、章节图片抓取（并发 + 进度 + 失败重试）。"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from ..core.client import ManwaError
from ..core.models import Chapter, PageSlice


class SelectionError(ValueError):
    pass


def _as_int(text: str) -> int:
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        raise SelectionError(f"无法识别的数字：{text}")


def parse_chapter_expr(expr: str, comic) -> tuple[list[Chapter], dict[int, list[PageSlice]]]:
    """解析 -c 表达式。

    支持：
      31 / 31,35,40 / 31-40 / 5:201- / 5:201-400 / 31:1-5,31:10-15
    返回 (选中的话, {话序号: [页段]})。
    """
    expr = (expr or "").strip()
    if not expr:
        raise SelectionError("章节表达式为空")

    indexes: set[int] = set()
    slices: dict[int, list[PageSlice]] = {}

    for token in re.split(r"[,，]", expr):
        token = token.strip()
        if not token:
            continue
        token = token.replace("P", "").replace("p", "")
        if ":" in token:
            index_part, page_part = token.split(":", 1)
            index = _as_int(index_part)
            if index < 1 or index > comic.chapter_count:
                raise SelectionError(f"第 {index} 话不存在（共 {comic.chapter_count} 话）")
            if "-" in page_part:
                start_text, end_text = page_part.split("-", 1)
                start = _as_int(start_text) if start_text.strip() else None
                end = _as_int(end_text) if end_text.strip() else None
            else:
                start = _as_int(page_part)
                end = start
            indexes.add(index)
            slices.setdefault(index, []).append(PageSlice(index, start, end))
        elif "-" in token:
            left, right = token.split("-", 1)
            start = _as_int(left)
            end = _as_int(right)
            if start > end:
                start, end = end, start
            if start < 1 or end > comic.chapter_count:
                raise SelectionError(
                    f"话范围 {start}-{end} 超出 1-{comic.chapter_count}"
                )
            indexes.update(range(start, end + 1))
        else:
            index = _as_int(token)
            if index < 1 or index > comic.chapter_count:
                raise SelectionError(f"第 {index} 话不存在（共 {comic.chapter_count} 话）")
            indexes.add(index)

    if not indexes:
        raise SelectionError("没有选中任何话")

    chapters = [
        chapter for chapter in comic.chapters if chapter.index in indexes
    ]
    chapters.sort(key=lambda chapter: chapter.index)
    return chapters, slices


class DownloadService:
    def __init__(self, settings, client, cache):
        self.settings = settings
        self.client = client
        self.cache = cache

    async def fetch_chapter(self, comic, chapter: Chapter, on_progress=None) -> list[Path]:
        """抓一话的全部图片，命中缓存直接返回。"""
        chapter_dir = self.cache.chapter_dir(comic.id, chapter.id, chapter.index)
        chapter_dir.mkdir(parents=True, exist_ok=True)

        cached = self.cache.images(chapter_dir)
        if cached:
            if on_progress:
                on_progress(len(cached), len(cached))
            return cached

        urls = await self.client.chapter_images(chapter.id)
        semaphore = asyncio.Semaphore(self.settings.download_concurrency)
        done = 0
        failed: list[str] = []

        async def worker(position: int, url: str):
            nonlocal done
            suffix = Path(url.split("?")[0]).suffix or ".webp"
            if suffix.lower() not in (".webp", ".jpg", ".jpeg", ".png", ".gif"):
                suffix = ".webp"
            dest = chapter_dir / f"{position:03d}{suffix}"
            async with semaphore:
                try:
                    await self.client.download_image(url, dest)
                except Exception:
                    failed.append(url)
                finally:
                    done += 1
                    if on_progress:
                        on_progress(done, len(urls))

        await asyncio.gather(*(worker(i + 1, url) for i, url in enumerate(urls)))
        files = self.cache.images(chapter_dir)
        if failed:
            raise ManwaError(
                f"第 {chapter.index} 话有 {len(failed)}/{len(urls)} 张图下载失败，已下载的会保留缓存"
            )
        if not files:
            raise ManwaError(f"第 {chapter.index} 话没有可用的图片")
        return files
