"""业务层：搜索/分类/详情/话列表的取数与文案格式化。"""

from __future__ import annotations

import random
import re

from ..core.client import ManwaError
from ..core.config import AREA_OPTIONS, END_OPTIONS, GENDER_OPTIONS, SORT_OPTIONS


class CatalogService:
    def __init__(self, settings, client, text):
        self.settings = settings
        self.client = client
        self.text = text

    # ---------------- 取数 ----------------
    async def search(self, keyword: str, page: int = 1):
        comics = await self.client.search(keyword, page)
        return comics

    async def browse(
        self,
        tag: str = "",
        gender: str = "全部",
        area: str = "全部",
        end: str = "全部",
        sort: str = "最新",
        page: int = 1,
    ):
        comics = await self.client.browse(
            tag=tag or "",
            gender=GENDER_OPTIONS.get(gender, "-1"),
            area=AREA_OPTIONS.get(area, ""),
            end=END_OPTIONS.get(end, ""),
            sort=SORT_OPTIONS.get(sort, "-1"),
            page=page,
        )
        return comics

    async def detail(self, book_id: str):
        return await self.client.detail(book_id)

    # ---------------- 文案 ----------------
    def format_list(self, title: str, comics: list, page: int, next_cmd: str, note: str = "") -> str:
        lines = [f"📚 {title}"]
        if not comics:
            lines.append("没有找到结果，换个关键词/标签试试。")
            return "\n".join(lines)
        lines.append(f"第 {page} 页 · 本页 {len(comics)} 条")
        if note:
            lines.append(note)
        limit = int(getattr(self.settings, "list_page_limit", 0) or 0)
        shown = comics[:limit] if limit > 0 else comics
        if limit > 0 and len(comics) > limit:
            lines.append(f"只显示前 {limit} 条（list_page_limit），其余可到站点看或用 /mwv <漫画ID>")
        lines.append("")
        for index, comic in enumerate(shown, start=1):
            line = f"{index}. [MW{comic.id}] {self.text.safe_text(comic.title, self.settings.convert_title)}"
            lines.append(line)
        lines.append("")
        lines.append("看详情：/mwv <漫画ID>   下载：/mw <漫画ID>")
        if next_cmd:
            lines.append(f"下一页：{next_cmd}（或发「下页」）")
        return "\n".join(lines)

    def format_detail(self, comic) -> str:
        safe_title = self.text.safe_text(comic.title, self.settings.convert_title)
        lines = [f"📖 {safe_title}", f"🆔 MW{comic.id}"]
        if comic.author:
            lines.append(f"✍️ 作者：{self.text.safe_text(comic.author)}")
        meta = []
        if comic.status:
            meta.append(comic.status)
        if comic.region:
            meta.append(comic.region)
        if comic.kind:
            meta.append(comic.kind)
        if meta:
            lines.append("🏷️ " + " / ".join(meta))
        if comic.tags:
            tags = [self.text.safe_text(tag) for tag in comic.tags[:12]]
            lines.append("🔖 " + "、".join(tags))
        if comic.update_time:
            lines.append(f"🕒 更新：{comic.update_time}")
        lines.append(f"📄 共 {comic.chapter_count} 话")
        if comic.description:
            desc = self.text.safe_text(comic.description)
            lines.append("")
            lines.append(desc[:300] + ("…" if len(desc) > 300 else ""))
        lines.append("")
        lines.append(f"话列表：/mwlist {comic.id}")
        lines.append(f"下载整本：/mw {comic.id}")
        return "\n".join(lines)

    def chapter_page(self, comic, page: int):
        per_page = self.settings.per_page
        total = comic.chapter_count
        total_pages = max(1, (total + per_page - 1) // per_page)
        page = min(max(1, page), total_pages)
        start = (page - 1) * per_page
        chunk = comic.chapters[start:start + per_page]
        lines = [f"📄 {self.text.safe_text(comic.title)} · 话列表 第 {page}/{total_pages} 页"]
        for chapter in chunk:
            raw_title = self.text.safe_text(chapter.title or "")
            raw_title = re.sub(r"^第\s*\d+\s*话\s*", "", raw_title).strip()
            title = raw_title or f"第{chapter.index}话"
            lines.append(f"第{chapter.index}话 [MW{chapter.id}] {title}")
        lines.append("")
        lines.append(f"下载整本：/mw {comic.id}")
        lines.append(f"下载指定话：/mw {comic.id} -c {chunk[0].index}-{chunk[-1].index}" if chunk else "")
        next_cmd = ""
        if page < total_pages:
            next_cmd = f"/mwlist {comic.id} {page + 1}"
            lines.append(f"下一页：{next_cmd}（或发「下页」）")
        return "\n".join(line for line in lines if line), total_pages, next_cmd

    @staticmethod
    def pick_random(comics: list):
        return random.choice(comics) if comics else None

    @staticmethod
    def friendly_error(exc: Exception, action: str) -> str:
        if isinstance(exc, ManwaError):
            return f"⚠️ {action}失败：{exc}"
        return f"⚠️ {action}失败：{type(exc).__name__}: {exc}"
