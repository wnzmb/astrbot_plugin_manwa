"""搜索、标签搜索、随机抽漫。"""

import re

from astrbot.api.event import AstrMessageEvent


class SearchHandler:
    def __init__(self, settings, access, catalog, messaging, pagination):
        self.settings = settings
        self.access = access
        self.catalog = catalog
        self.messaging = messaging
        self.pagination = pagination

    def _args(self, event) -> list[str]:
        return (event.message_str or "").split()

    @staticmethod
    def _keyword_page(parts: list[str]) -> tuple[str, int]:
        """解析关键词和末尾页码；页码必须是大于 0 的整数。"""
        page = 1
        if len(parts) > 1 and re.fullmatch(r"[+-]?\d+", parts[-1]):
            page = int(parts[-1])
            if page < 1:
                raise ValueError("页码必须是大于 0 的整数")
            parts = parts[:-1]
        return " ".join(parts).strip(), page

    async def _search(self, event, keyword: str, page: int, title: str, next_prefix: str, tag_mode: bool):
        # 新搜索先清掉上一轮翻页会话，避免旧关键词被 /mwnext 带出来。
        self.pagination.clear(event)
        try:
            if tag_mode:
                comics, has_next = await self.catalog.browse_page(tag=keyword, page=page)
            else:
                comics, has_next = await self.catalog.search_page(keyword, page)
        except Exception as exc:
            self.pagination.clear(event)
            yield self.messaging.plain(event, self.catalog.search_error(exc))
            return

        # 站点搜索结果通常是敏感词；命令里不重复写原词，避免命令本身触发违规。
        display_keyword = self.messaging.output_text(event, keyword)
        if tag_mode:
            # 标签列表展示的是拼音时，/mwt 可以用拼音还原成原词，下一页命令仍然可执行。
            next_keyword = display_keyword or "<关键词>"
        else:
            next_keyword = keyword if display_keyword == keyword else "<关键词>"
        visible_next_cmd = (
            f"{next_prefix} {next_keyword} {page + 1}" if has_next else ""
        )
        internal_next_cmd = f"{next_prefix} {keyword} {page + 1}" if has_next else ""
        note = "" if tag_mode else "（标题/作者/标签都会命中，未限定字段）"
        text = self.catalog.format_list(title, comics, page, visible_next_cmd, note)
        if comics or page > 1:
            self.pagination.remember(event, internal_next_cmd, page, has_next)
        yield self.messaging.plain(event, text)

    async def site(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        args = self._args(event)
        if len(args) < 2:
            yield self.messaging.plain(
                event,
                "用法：/mws <关键词> [页码]\n"
                "示例：/mws 魔咒\n"
                "      /mws 魔咒 2",
            )
            return
        try:
            keyword, page = self._keyword_page(args[1:])
        except ValueError as exc:
            yield self.messaging.plain(event, f"⚠️ {exc}\n用法：/mws <关键词> [页码]")
            return
        if not keyword:
            yield self.messaging.plain(event, "关键词不能为空")
            return
        # 纯数字先当书号试一次；查不到直接报错，不再回落全站搜索。
        # 站点对无效数字关键词会返回默认列表，回落会展示与用户输入无关的结果。
        if self.settings.numeric_search_as_album and keyword.isdigit():
            try:
                comic = await self.catalog.detail(keyword)
            except Exception as exc:
                self.pagination.clear(event)
                yield self.messaging.plain(event, self.catalog.view_error(exc))
                return
            if comic is not None:
                yield self.messaging.plain(event, self.catalog.format_detail(comic))
                return
            self.pagination.clear(event)
            yield self.messaging.plain(event, "❌ 查无此本/话，请检查 ID 是否正确")
            return
        yield self.messaging.plain(
            event,
            f"🔍 全站搜索{self.messaging.output_text(event, keyword)}（第{page}页）...",
        )
        async for message in self._search(event, keyword, page, f"搜索：{keyword}", "/mws", False):
            yield message

    async def tag(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        args = self._args(event)
        if len(args) < 2:
            yield self.messaging.plain(
                event,
                "用法：/mwt <标签> [页码]\n"
                "示例：/mwt 热血\n"
                "      /mwt 大女主 2\n"
                "可用标签见 /mwcat",
            )
            return
        try:
            tag, page = self._keyword_page(args[1:])
        except ValueError as exc:
            yield self.messaging.plain(event, f"⚠️ {exc}\n用法：/mwt <标签> [页码]")
            return
        if not tag:
            yield self.messaging.plain(event, "标签不能为空")
            return
        tag = self.messaging.text.restore_tag(tag)
        async for message in self._search(event, tag, page, f"标签：{tag}", "/mwt", True):
            yield message

    async def random(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        args = self._args(event)
        tag = " ".join(args[1:]).strip()

        if tag:
            yield self.messaging.plain(event, f"🎲 正在从「{tag}」标签随机抽一个...")
        else:
            yield self.messaging.plain(event, "🎲 正在从排行榜随机抽一个漫画...")

        try:
            if tag:
                comics, _has_next = await self.catalog.search_page(tag, 1)
                if not comics:
                    yield self.messaging.plain(
                        event,
                        f"🎲 没有找到与「{tag}」相关的漫画，请换个关键词。\n"
                        "特殊符号（如 #）可能无法被搜索接口识别。",
                    )
                    return
            else:
                sections = await self.catalog.rank_sections()
                comics = []
                for section in sections or []:
                    comics.extend(section.get("items") or [])
                if not comics:
                    yield self.messaging.plain(
                        event,
                        "🎲 暂时没有抽到漫画：排行榜未返回结果。\n"
                        "请稍后再试，或使用 /mwrand 关键词 从搜索中随机抽取。",
                    )
                    return
        except Exception as exc:
            yield self.messaging.plain(event, self.catalog.friendly_error(exc, "随机抽漫"))
            return

        item = self.catalog.pick_random(comics)
        if item is None:
            yield self.messaging.plain(event, "没有抽到漫画，换个标签试试")
            return
        if isinstance(item, dict):
            book_id = str(item.get("id", "") or "")
            title = item.get("title", "") or ""
        else:
            book_id = str(getattr(item, "id", "") or "")
            title = getattr(item, "title", "") or ""

        if not book_id:
            yield self.messaging.plain(event, "没有抽到漫画，换个标签试试")
            return

        try:
            detail = await self.catalog.detail(book_id)
        except Exception:
            yield self.messaging.plain(
                event,
                f"🎲 抽到了！\n\n📖 {title}\n🆔 MW{book_id}\n\n"
                f"发 /mwv {book_id} 看详情",
            )
            return

        safe_title = self.messaging.text.safe_text(
            detail.title or title, self.settings.convert_title
        )
        tags = [
            self.messaging.text.safe_text(tag_item, self.settings.convert_tags)
            for tag_item in (detail.tags or [])[:5]
        ]
        _page_label, page_value = self.catalog.detail_page_info(detail)
        lines = [
            "🎲 抽到了！",
            "",
            f"📖 {safe_title}",
            f"🆔 MW{detail.id or book_id}",
        ]
        if tags:
            lines.append(f"🏷️ {', '.join(tags)}")
        lines.extend(
            [
                "",
                f"📄 {len(detail.chapters)}话 / {page_value}",
                "",
                f"发 /mw {detail.id or book_id} 下载",
            ]
        )
        yield self.messaging.plain(event, "\n".join(lines))
