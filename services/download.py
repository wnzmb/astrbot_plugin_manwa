"""下载执行：整话/页段抓取、重试、部分失败与已发送页段去重。

对齐 jmcomic 的 `services/download.py`：
- 按话下载，缓存命中直接复用；
- 页段请求只拉 1..max_page 的连续前缀，后续更大页码只补差额；
- 单图失败自动重试，整话失败按 `download_retry_times` 轮重试；
- 多轮后仍有缺图时返回「部分成功」，由上层决定是否先发已完成页；
- 连续失败切换源站域名再试；
- 记录本批次已发送的页段，避免批量目标重复发同一个文件。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from astrbot.api import logger

from ..core.client import ManwaError
from ..core.models import Chapter, PageSlice
from .selection import select_chapters


class SelectionError(ValueError):
    pass


def parse_chapter_expr(expr: str, comic):
    """兼容旧接口：返回 (选中的话, {话序号: [PageSlice]})。

    新代码用 `selection.select_chapters()`；这里只给旧调用/测试用，
    解析失败时抛 SelectionError。
    """
    selected, invalid, notes = select_chapters(comic, expr)
    if not selected:
        detail = notes[0] if notes else (f"无效的话/页段：{', '.join(invalid)}" if invalid else "没有选中任何话")
        raise SelectionError(detail)

    chapters = []
    slices: dict[int, list[PageSlice]] = {}
    seen = set()
    for index, chapter, page_range in selected:
        if index not in seen:
            seen.add(index)
            chapters.append(chapter)
        if page_range:
            slices.setdefault(index, []).append(
                PageSlice(index, page_range[0], page_range[1])
            )
    chapters.sort(key=lambda item: item.index)
    return chapters, slices


class DownloadService:
    def __init__(self, settings, client, cache):
        self.settings = settings
        self.client = client
        self.cache = cache

    # ---------------- 参数 ----------------
    def _attempts(self) -> int:
        return max(1, int(getattr(self.settings, "download_retry_times", 3) or 1))

    def _interval(self) -> float:
        return max(
            0.0,
            float(getattr(self.settings, "download_retry_interval", 3.0) or 0.0),
        )

    def _image_threads(self) -> int:
        value = getattr(self.settings, "image_threads", None)
        if value is None:
            # 兼容旧配置：schema 已把 download_concurrency 换成 image_threads。
            value = getattr(self.settings, "download_concurrency", 5)
        return max(1, int(value or 5))

    # ---------------- 单话 ----------------
    async def ensure_chapter(self, comic, chapter: Chapter, max_page: int | None = None,
                             on_progress=None):
        """确保一话已下载，返回 (图片列表, 是否部分成功, 服务端总页数)。

        页段请求（max_page）只保证前 max_page 页落盘，缓存保持 1..N 连续。
        """
        index = chapter.index or 1
        chapter_dir = self.cache.chapter_dir(comic.id, chapter.id, index)

        if self.cache.chapter_complete(comic.id, chapter.id, index, max_page=max_page):
            files = self.cache.chapter_image_paths(comic.id, chapter.id, index)
            if max_page:
                files = files[: int(max_page)]
            if on_progress:
                on_progress(len(files), len(files))
            return files, False, len(files)

        chapter_dir.mkdir(parents=True, exist_ok=True)
        urls = await self.client.chapter_images(chapter.id)
        total = len(urls)
        if total <= 0:
            raise ManwaError(f"第 {index} 话没有解析到图片")
        # 先记页数，后续判断半成品缓存时不用再请求详情
        try:
            self.cache.set_chapter_page_count(comic.id, chapter.id, index, total)
        except Exception as exc:
            logger.debug(f"记录话页数失败：{exc}")

        target = min(int(max_page), total) if max_page else total
        attempts = self._attempts()
        failed_positions: list[int] = []
        for attempt in range(1, attempts + 1):
            failed_positions = []
            done = 0

            semaphore = asyncio.Semaphore(self._image_threads())

            async def worker(position: int, url: str):
                nonlocal done
                dest = self._dest(chapter_dir, position, url)
                async with semaphore:
                    try:
                        await self.client.download_image(url, dest)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        failed_positions.append(position)
                    finally:
                        done += 1
                        if on_progress:
                            on_progress(min(done, target), target)

            pending = [
                (position, urls[position - 1])
                for position in range(1, target + 1)
                if not self._dest(chapter_dir, position, urls[position - 1]).exists()
            ]
            if not pending:
                break
            await asyncio.gather(*(worker(position, url) for position, url in pending))
            if not failed_positions:
                break
            if attempt < attempts:
                logger.warning(
                    f"第 {index} 话第 {attempt} 轮仍有 {len(failed_positions)} 张图失败，稍后重试"
                )
                await asyncio.sleep(self._interval())
                if attempt >= 2:
                    # 连续两轮失败，切域名再试（和 jmcomic 一致）
                    self.client.failover_domain()

        files = self.cache.chapter_image_paths(comic.id, chapter.id, index)
        if max_page:
            files = files[: int(max_page)]
        if not files:
            raise ManwaError(f"第 {index} 话没有可用的图片（共 {total} 页全部失败）")
        partial = len(files) < target
        if partial:
            logger.warning(
                f"第 {index} 话只拿到 {len(files)}/{target} 页，先按部分成功处理"
            )
        return files, partial, total

    @staticmethod
    def _dest(chapter_dir: Path, position: int, url: str) -> Path:
        suffix = Path(url.split("?")[0]).suffix or ".webp"
        if suffix.lower() not in (".webp", ".jpg", ".jpeg", ".png", ".gif"):
            suffix = ".webp"
        return chapter_dir / f"{position:03d}{suffix}"

    async def fetch_chapter(self, comic, chapter: Chapter, on_progress=None) -> list[Path]:
        """兼容旧调用：抓整话并返回图片列表，部分失败直接抛错。"""
        files, partial, _total = await self.ensure_chapter(
            comic, chapter, max_page=None, on_progress=on_progress
        )
        if partial:
            raise ManwaError(f"第 {chapter.index} 话图片不完整（{len(files)} 页）")
        return files

    # ---------------- 已发送页段去重 ----------------
    @staticmethod
    def add_sent_ranges(sent_ranges: dict, chapter_id: str, start: int, end: int) -> None:
        ranges = sent_ranges.setdefault(str(chapter_id), [])
        ranges.append((int(start), int(end)))
        ranges.sort()
        merged: list[tuple[int, int]] = []
        for item_start, item_end in ranges:
            if merged and item_start <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(merged[-1][1], item_end))
            else:
                merged.append((item_start, item_end))
        sent_ranges[str(chapter_id)] = merged

    @staticmethod
    def range_covered(sent_ranges: dict, chapter_id: str, start: int, end: int) -> bool:
        return any(
            item_start <= start and item_end >= end
            for item_start, item_end in sent_ranges.get(str(chapter_id), [])
        )

    def filter_duplicate_units(self, units, sent_ranges: dict):
        """过滤本批次已经发送过的章节/页段，返回 (保留, 跳过的话序号)。"""
        kept = []
        skipped: list[int] = []
        for unit in units:
            if self.range_covered(sent_ranges, unit.chapter.id, unit.start, unit.end):
                if unit.index not in skipped:
                    skipped.append(unit.index)
                continue
            kept.append(unit)
        return kept, skipped
