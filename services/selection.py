"""下载选择：-c 话/页段解析、页段展开、分册规划、续传表达式。

和 jmcomic 的 `services/selection.py` 保持同一套语义：
- 解析尽量宽容：非法项收集到 invalid/notes，而不是整条命令报错；
- 页段（5:201-400）只下载 1..最大结束页 的连续前缀，缓存永远是 1..N；
- 同一话的多个不连续页段分别保留，命名时逐个标注；
- PDF 整章优先，仅单章超过页数上限时按页切；
- ZIP 同时受「话数上限」和「页数上限」约束。
"""

from __future__ import annotations

import re

from ..core.models import Chapter, Comic, PageUnit


def parse_page_range(part: str, notes: list[str]) -> tuple[int, int | None] | None:
    """解析页段：201-400 / 201- / 201，返回 (start, end|None)。"""
    raw = str(part).strip()
    if not raw:
        notes.append("页码范围为空，已忽略")
        return None
    if "-" in raw:
        left, right = raw.split("-", 1)
        left, right = left.strip(), right.strip()
        if not left.isdigit() or (right and not right.isdigit()):
            notes.append(f"页码 {part} 格式不正确，已忽略")
            return None
        start = int(left)
        end = int(right) if right else None
        if start <= 0 or (end is not None and end <= 0):
            notes.append(f"页码 {part} 必须大于 0，已忽略")
            return None
        if end is not None and start > end:
            notes.append(f"页码 {part} 范围倒置，已按 {end}-{start} 处理")
            start, end = end, start
        return start, end
    if raw.isdigit():
        value = int(raw)
        if value <= 0:
            notes.append(f"页码 {part} 必须大于 0，已忽略")
            return None
        return value, value
    notes.append(f"页码 {part} 格式不正确，已忽略")
    return None


def merge_page_ranges(ranges: list[tuple[int, int | None]]) -> list[tuple[int, int | None]]:
    """只合并重叠或相邻的页段，保留不连续区间。"""
    values: list[tuple[int, int | None]] = []
    for item in ranges or []:
        try:
            start = int(item[0])
            end = None if item[1] is None else int(item[1])
        except (TypeError, ValueError, IndexError):
            continue
        if start <= 0:
            continue
        if end is not None and end < start:
            start, end = end, start
        if start <= 0:
            continue
        values.append((start, end))
    values.sort(key=lambda item: (item[0], item[1] is None))

    merged: list[tuple[int, int | None]] = []
    for start, end in values:
        if not merged:
            merged.append((start, end))
            continue
        last_start, last_end = merged[-1]
        if last_end is None:
            continue
        if start <= last_end + 1:
            if end is None or end > last_end:
                merged[-1] = (last_start, end)
        else:
            merged.append((start, end))
    return merged


def format_index_ranges(indexes) -> str:
    """把话序号压缩成 1-3,5,7-9（用于摘要与续传表达式）。"""
    values = sorted({int(value) for value in indexes})
    if not values:
        return ""
    parts = []
    start = prev = values[0]
    for value in values[1:]:
        if value == prev + 1:
            prev = value
            continue
        parts.append(f"{start}-{prev}" if start != prev else str(start))
        start = prev = value
    parts.append(f"{start}-{prev}" if start != prev else str(start))
    return ",".join(parts)


def select_chapters(comic: Comic, expr: str | None):
    """解析 -c：2 / 2-4 / 2,5,7 / 5:201-400 / 5:1-5,5:10-15。

    返回 ([(话序号, Chapter, 页段|None)], 无效项, 提示)，页段为 (起始页, 结束页|None)。
    """
    chapters = list(comic.chapters)
    expr = str(expr) if expr is not None else ""
    if expr.lower().startswith("latest:"):
        raw = expr.split(":", 1)[1].strip()
        if not raw.isdigit() or int(raw) <= 0:
            return [], [expr], ["-latest 需要大于 0 的整数"]
        count = min(int(raw), len(chapters))
        if count <= 0:
            return [], [expr], ["漫画没有可用话"]
        expr = f"{len(chapters) - count + 1}-{len(chapters)}"
    if not expr:
        return [(i + 1, chapter, None) for i, chapter in enumerate(chapters)], [], []

    indexes: set[int] = set()
    whole: set[int] = set()
    page_ranges: dict[int, list[tuple[int, int | None]]] = {}
    invalid: list[str] = []
    notes: list[str] = []
    for part in re.split(r"[,，]", expr):
        part = part.strip()
        if not part:
            continue
        if ":" in part or "：" in part:
            chapter_part, page_part = re.split(r"[:：]", part, maxsplit=1)
            chapter_part = chapter_part.strip()
            if not chapter_part.isdigit():
                invalid.append(part)
                notes.append(f"{part} 页码范围只能用于单个话，例如 5:201-400")
                continue
            value = int(chapter_part)
            if value <= 0:
                invalid.append(part)
                continue
            page_range = parse_page_range(page_part, notes)
            if page_range is None:
                invalid.append(part)
                continue
            if value in whole:
                notes.append(f"第{value}话已选择整话，忽略其页段 {part}")
                continue
            page_ranges.setdefault(value, []).append(page_range)
            indexes.add(value)
        elif "-" in part:
            left, right = part.split("-", 1)
            if left.strip().isdigit() and right.strip().isdigit():
                start, end = int(left), int(right)
                if start <= 0 or end <= 0:
                    invalid.append(part)
                    continue
                if start > end:
                    notes.append(f"{part} 范围倒置，已按 {end}-{start} 处理")
                    start, end = end, start
                if end - start > 10000:
                    invalid.append(part)
                    notes.append(f"{part} 范围过大，已忽略")
                    continue
                indexes.update(range(start, end + 1))
                for value in range(start, end + 1):
                    whole.add(value)
                    page_ranges.pop(value, None)
            else:
                invalid.append(part)
                notes.append(f"{part} 不是有效话格式，已忽略")
        elif part.isdigit():
            value = int(part)
            if value <= 0:
                invalid.append(part)
            else:
                indexes.add(value)
                whole.add(value)
                page_ranges.pop(value, None)
        else:
            invalid.append(part)
            notes.append(f"{part} 不是有效章节格式，已忽略")

    selected: list[tuple[int, Chapter, tuple[int, int | None] | None]] = []
    for index in sorted(indexes):
        if not 1 <= index <= len(chapters):
            invalid.append(str(index))
            continue
        chapter = chapters[index - 1]
        if index in whole:
            selected.append((index, chapter, None))
            continue
        for page_range in merge_page_ranges(page_ranges.get(index, [])):
            selected.append((index, chapter, page_range))
    return selected, invalid, notes


def photo_page_total(comic: Comic, chapter: Chapter, cached_total: int, cache=None) -> int:
    """服务端总页数优先取缓存里记录的 page_count，其次用已缓存页数。"""
    if cache is not None:
        try:
            expected = int(cache.chapter_page_count(comic.id, chapter.id) or 0)
        except Exception:
            expected = 0
        if expected > 0:
            return expected
    return max(0, int(cached_total))


def expand_page_units(comic: Comic, selected, cache, page_limit: int) -> list[PageUnit]:
    """把选中章节展开成页段；只有单章超过 page_limit 时才切成多个页段。"""
    units: list[PageUnit] = []
    for index, chapter, page_range in selected:
        cached_total = len(cache.images(cache.chapter_dir(comic.id, chapter.id, index)))
        if cached_total <= 0:
            units.append(PageUnit(index, chapter, 1, 0, 0))
            continue
        total = photo_page_total(comic, chapter, cached_total, cache)
        start, end = 1, cached_total
        if page_range:
            start = max(1, min(int(page_range[0]), cached_total))
            end = cached_total if page_range[1] is None else min(int(page_range[1]), cached_total)
            if end < start:
                start, end = end, start
        if page_limit and page_limit > 0:
            cursor = start
            while cursor <= end:
                chunk_end = min(end, cursor + page_limit - 1)
                units.append(PageUnit(index, chapter, cursor, chunk_end, total))
                cursor = chunk_end + 1
        else:
            units.append(PageUnit(index, chapter, start, end, total))
    return units


def pack_units(units: list[PageUnit], max_pages: int | None = None,
               max_units: int | None = None) -> list[list[PageUnit]]:
    """按页段贪心装册：页数或份数先到上限就换下一册。"""
    groups: list[list[PageUnit]] = []
    current: list[PageUnit] = []
    current_pages = 0
    for unit in units:
        if current:
            over_pages = max_pages is not None and current_pages + unit.pages > max_pages
            over_units = (
                max_units is not None
                and len({item.index for item in current}) >= max_units
            )
            if over_pages or over_units:
                groups.append(current)
                current = []
                current_pages = 0
        current.append(unit)
        current_pages += unit.pages
    if current:
        groups.append(current)
    return groups


def normalize_selected_ranges(comic: Comic, selected, cache):
    """下载完成后按实际图片数夹取页码，返回 (新选择, 提示)。"""
    result = []
    notes: list[str] = []
    for index, chapter, page_range in selected:
        if not page_range:
            result.append((index, chapter, None))
            continue
        total = len(cache.images(cache.chapter_dir(comic.id, chapter.id, index)))
        start, end = page_range
        if total <= 0:
            result.append((index, chapter, page_range))
            continue
        if start > total:
            notes.append(f"第{index}话只有{total}页，页码 {start} 超出范围，已忽略该话")
            continue
        if end is not None and end > total:
            notes.append(f"第{index}话只有{total}页，结束页已调整为{total}")
            end = total
        if end is not None and end < start:
            start, end = end, start
        result.append((index, chapter, (start, end)))
    return result, notes


def plan_pdf_groups(comic: Comic, selected, cache, page_limit: int) -> list[list[PageUnit]]:
    units = expand_page_units(comic, selected, cache, page_limit)
    return pack_units(units, max_pages=page_limit)


def plan_zip_groups(comic: Comic, selected, cache, group_size: int,
                    page_limit: int) -> list[list[PageUnit]]:
    units = expand_page_units(comic, selected, cache, page_limit)
    return pack_units(
        units,
        max_pages=page_limit or None,
        max_units=group_size,
    )


def plan_photo_groups(comic: Comic, chapter: Chapter, cache, page_limit: int,
                      selected_range=None) -> list[list[PageUnit]]:
    """单章节目标：按 page_limit 切页；-c 页段同样支持。"""
    selected = [(chapter.index or 1, chapter, selected_range)]
    units = expand_page_units(comic, selected, cache, page_limit)
    return pack_units(units, max_pages=page_limit)


def resume_expr(groups: list[list[PageUnit]]) -> str:
    """把剩余分组压缩成 -c 表达式：整话写 31-35，页段写 5:201-。"""
    info: dict[int, dict] = {}
    order: list[int] = []
    for group in groups:
        for unit in group:
            if unit.index not in info:
                info[unit.index] = {"ranges": [], "total": unit.total}
                order.append(unit.index)
            info[unit.index]["ranges"].append((unit.start, unit.end))

    parts: list[str] = []
    whole: list[int] = []

    def flush_whole() -> None:
        if whole:
            parts.append(format_index_ranges(whole))
            whole.clear()

    for index in order:
        total = info[index]["total"]
        ranges = merge_page_ranges(info[index]["ranges"])
        if any(start <= 1 and end is not None and end >= total for start, end in ranges):
            whole.append(index)
            continue
        flush_whole()
        for start, end in ranges:
            end_text = "" if end is None or end >= total else f"{end:03d}"
            parts.append(f"{index}:{start:03d}-{end_text}")
    flush_whole()
    return ",".join(part for part in parts if part)
