"""分类浏览、排行榜、下载历史、域名状态。"""

import re

from astrbot.api.event import AstrMessageEvent

from ..core.config import AREA_OPTIONS, END_OPTIONS, GENDER_OPTIONS, SORT_OPTIONS
from ..core.parsing import RANK_NAMES, normalize_rank_type, parse_positive_page

RANK_USAGE = (
    "用法：/mwrank [hot|new|end] [页码]\n"
    "  hot 人气榜（默认） | new 新番榜 | end 完结榜\n"
    "示例：/mwrank new 2"
)

TAG_HINT = (
    "热血、玄幻、恋爱、冒险、古风、都市、穿越、奇幻、搞笑、少年、战斗、重生、逆袭、"
    "后宫、系统、耽美、韩漫、完整版、大女主、悬疑、纯爱、百合、校园、职场、御姐、"
    "人妻、NTR、治愈、美食、科幻、BL"
)

# 分类参数既接受 --area，也接受 -area（聊天客户端会把 -- 渲染成 –）
FLAG_NAMES = {
    "--gender", "-gender",
    "--area", "-area",
    "--end", "-end",
    "--sort", "-sort",
}


def parse_category_args(args: list[str]) -> tuple[str, int, dict]:
    """解析 /mwcat 参数，返回 (标签, 页码, flags)。"""
    flags: dict[str, str] = {}
    tag_parts: list[str] = []
    page = 1
    index = 0
    while index < len(args):
        token = args[index]
        if token in FLAG_NAMES and index + 1 < len(args):
            flags[token.lstrip("-")] = args[index + 1]
            index += 2
            continue
        if token.isdigit():
            page = max(1, int(token))
        else:
            tag_parts.append(token)
        index += 1
    return " ".join(tag_parts).strip(), page, flags


def build_next_cmd(tag: str, page: int, flags: dict) -> str:
    """下一页命令；选项用单横线，避免聊天端把 -- 渲染成 –。"""
    parts = ["/mwcat"]
    if tag:
        parts.append(tag)
    parts.append(str(page + 1))
    for key in ("gender", "area", "end", "sort"):
        if key in flags:
            parts.extend([f"-{key}", flags[key]])
    return " ".join(parts)


class LibraryHandler:
    def __init__(self, settings, access, catalog, client, messaging, pagination, history, domains):
        self.settings = settings
        self.access = access
        self.catalog = catalog
        self.client = client
        self.messaging = messaging
        self.pagination = pagination
        self.history_service = history
        self.domains = domains

    # ---------------- 分类 ----------------
    async def category(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return

        args = (event.message_str or "").split()[1:]
        if not args:
            yield self.messaging.plain(
                event,
                "用法：/mwcat [标签] [页码] [-gender 一般向] [-area 韩漫] [-end 完结] [-sort 收藏]\n"
                "（前缀一个或两个连字符都认）\n\n"
                f"标签（实测有内容）：\n{TAG_HINT}\n\n"
                f"受众：{'、'.join(GENDER_OPTIONS)}\n"
                f"地区：{'、'.join(AREA_OPTIONS)}\n"
                f"状态：{'、'.join(END_OPTIONS)}\n"
                f"排序：{'、'.join(SORT_OPTIONS)}\n\n"
                "示例：/mwcat 韩漫 -area 韩漫 -sort 收藏\n"
                "      /mwcat 热血 2",
            )
            return

        tag, page, flags = parse_category_args(args)
        gender = flags.get("gender", "全部")
        area = flags.get("area", "全部")
        end = flags.get("end", "全部")
        sort = flags.get("sort", "最新")
        for label, value, mapping in (
            ("受众", gender, GENDER_OPTIONS),
            ("地区", area, AREA_OPTIONS),
            ("状态", end, END_OPTIONS),
            ("排序", sort, SORT_OPTIONS),
        ):
            if value not in mapping:
                yield self.messaging.plain(
                    event, f"⚠️ {label}「{value}」不可用，可选：{'、'.join(mapping)}"
                )
                return

        try:
            comics = await self.catalog.browse(
                tag=tag, gender=gender, area=area, end=end, sort=sort, page=page
            )
        except Exception as exc:
            yield self.messaging.plain(event, self.catalog.friendly_error(exc, "分类浏览"))
            return

        title = f"分类：{tag or '全部'}"
        extra = []
        if gender != "全部":
            extra.append(gender)
        if area != "全部":
            extra.append(area)
        if end != "全部":
            extra.append(end)
        if sort != "最新":
            extra.append(sort)
        if extra:
            title += "（" + " / ".join(extra) + "）"

        next_cmd = ""
        if comics:
            next_cmd = build_next_cmd(tag, page, flags)

        text = self.catalog.format_list(title, comics, page, next_cmd)
        self.pagination.remember(event, next_cmd, page, bool(next_cmd))
        yield self.messaging.plain(event, text)

    # ---------------- 历史 ----------------
    @staticmethod
    def _history_line(item: dict, index: int | None = None) -> str:
        prefix = f"{index}. " if index is not None else "· "
        return (
            f"{prefix}{item.get('time', '')} [MW{item.get('id', '')}] "
            f"《{item.get('title', '')}》  {item.get('chapters', 0)} 话 / "
            f"{item.get('pages', 0)} 页 / {item.get('size_mb', 0)}MB"
        )

    def _history_line_plain(self, item: dict, index: int) -> str:
        """普通历史单条，版式对齐 jmhis：编号、截断标题、大小、时间。"""
        title = item.get("title", "")
        safe_text = getattr(getattr(self.messaging, "text", None), "safe_text", None)
        if safe_text:
            title = safe_text(title, getattr(self.settings, "convert_title", True))
        return (
            f"{index}. [MW{item.get('id', '')}] {title[:30]}  "
            f"({item.get('size_mb', '?')}MB)  {item.get('time', '')}"
        )

    async def history(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        self.pagination.clear(event)
        args = (event.message_str or "").split()[1:]
        user_id = str(event.get_sender_id())

        if args and args[0].lower() == "clear":
            await self.history_service.clear_async(user_id)
            yield self.messaging.plain(event, "🧹 你的下载历史已清空")
            return

        show_all = any(token.lower() in ("-all", "all") for token in args)
        page = 1
        if show_all:
            page_seen = False
            for token in args:
                if token.lower() in ("-all", "all"):
                    continue
                if page_seen:
                    yield self.messaging.plain(
                        event, "用法：/mwhis [页码] -all\n页码只能填一个"
                    )
                    return
                try:
                    page = parse_positive_page(token)
                    page_seen = True
                except ValueError as exc:
                    yield self.messaging.plain(
                        event, f"⚠️ {exc}\n用法：/mwhis [页码] -all"
                    )
                    return

            if not self.access.is_admin(event):
                yield self.messaging.plain(event, "⚠️ 只有管理员可以使用 /mwhis -all")
                return
            data = await self.history_service.load_async()
            active_users = [(uid, items) for uid, items in data.items() if items]
            if not active_users:
                yield self.messaging.plain(
                    event,
                    "还没有任何成员的下载记录。\n"
                    "有成员下载后，这里会按成员分组显示；也可以让他们先用 /mw <书号> 下一本。",
                )
                return

            page_size = 10
            total_users = len(active_users)
            total_records = sum(len(items) for _uid, items in active_users)
            total_pages = max(
                1,
                max(
                    (len(items) + page_size - 1) // page_size
                    for _uid, items in active_users
                ),
            )
            if page > total_pages:
                yield self.messaging.plain(
                    event,
                    f"⚠️ 全部成员历史共 {total_records} 条，只有 {total_pages} 页，"
                    f"已到最后一页（/mwhis -all {total_pages}）",
                )
                return

            lines = []
            for uid, items in active_users:
                start = (page - 1) * page_size
                page_items = items[start:start + page_size]
                lines.append(
                    f"👤 用户 {uid}（共{len(items)}条，本页{len(page_items)}条）"
                )
                if not page_items:
                    lines.append("  （本页无记录）")
                for offset, item in enumerate(page_items, 1):
                    lines.append(
                        "  " + self._history_line(item, start + offset)
                    )
                lines.append("")

            reply = (
                f"🗂️ 全部成员下载历史（{total_users}人，共{total_records}条，"
                f"第{page}/{total_pages}页）\n\n"
                + "\n".join(lines)
            ).rstrip()
            nav = []
            if page > 1:
                nav.append(f"上一页：/mwhis -all {page - 1}")
            if page < total_pages:
                nav.append(f"下一页：/mwhis -all {page + 1}")
            if nav:
                reply += "\n\n" + "\n".join(nav)
            next_cmd = f"/mwhis -all {page + 1}" if page < total_pages else ""
            self.pagination.remember(
                event, next_cmd, page, bool(next_cmd), total_pages
            )
            yield self.messaging.plain(event, reply)
            return

        if len(args) > 1:
            yield self.messaging.plain(
                event,
                "用法：/mwhis [页码]\n"
                "示例：/mwhis　/mwhis 2　/mwhis clear（页码只能填一个）",
            )
            return
        try:
            page = parse_positive_page(args[0]) if args else 1
        except ValueError as exc:
            yield self.messaging.plain(
                event, f"⚠️ {exc}\n用法：/mwhis [页码]（示例：/mwhis 2）"
            )
            return

        items = await self.history_service.list_async(user_id)
        if not items:
            yield self.messaging.plain(
                event,
                "还没有下载记录。\n"
                "先下一本：/mw <书号> -c 1（只下第 1 话试试）。",
            )
            return

        per_page = self.settings.per_page
        total_pages = max(1, (len(items) + per_page - 1) // per_page)
        if page > total_pages:
            yield self.messaging.plain(
                event,
                f"⚠️ 下载历史共 {len(items)} 条，只有 {total_pages} 页，已到最后一页\n"
                f"🔙 回到最后一页：/mwhis {total_pages}",
            )
            return

        chunk = items[(page - 1) * per_page: page * per_page]
        start = (page - 1) * per_page
        lines = [
            f"📜 下载历史（第{page}/{total_pages}页，共{len(items)}条）：",
            "",
        ]
        lines.extend(
            self._history_line_plain(item, start + offset)
            for offset, item in enumerate(chunk, 1)
        )
        if page < total_pages:
            lines.append("")
            lines.append(f"下一页：/mwhis {page + 1}")
        if page > 1:
            lines.append(f"上一页：/mwhis {page - 1}")
        lines.append("")
        lines.append("/mwhis clear 清空历史")

        next_cmd = f"/mwhis {page + 1}" if page < total_pages else ""
        self.pagination.remember(
            event, next_cmd, page, bool(next_cmd), total_pages
        )
        yield self.messaging.plain(event, "\n".join(lines))

    # ---------------- 排行榜 ----------------
    async def ranking(self, event: AstrMessageEvent):
        """排行榜，用法：/mwrank [hot|new|end] [页码]"""
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        self.pagination.clear(event)

        args = (event.message_str or "").split()[1:]
        if len(args) > 2:
            yield self.messaging.plain(event, RANK_USAGE + "\n类型和页码各填一个")
            return

        rank_type = ""
        page = 1
        page_seen = False
        for token in args:
            value = normalize_rank_type(token)
            if value:
                if rank_type:
                    yield self.messaging.plain(event, RANK_USAGE + "\n榜单类型只能填一个")
                    return
                rank_type = value
                continue
            if re.fullmatch(r"[+-]?\d+", token):
                if page_seen:
                    yield self.messaging.plain(event, RANK_USAGE + "\n页码只能填一个")
                    return
                try:
                    page = parse_positive_page(token)
                except ValueError as exc:
                    yield self.messaging.plain(
                        event, f"⚠️ {exc}\n用法：/mwrank [hot|new|end] [页码]"
                    )
                    return
                page_seen = True
                continue
            yield self.messaging.plain(event, RANK_USAGE)
            return

        rank_type = rank_type or "hot"
        rank_name = RANK_NAMES.get(rank_type, "排行榜")
        yield self.messaging.plain(event, f"🏆 获取{rank_name} 第{page}页...")

        try:
            section = await self.catalog.rank(rank_type)
        except Exception as exc:
            yield self.messaging.plain(event, self.catalog.list_error(exc, "获取排行榜"))
            return
        if not section:
            yield self.messaging.plain(
                event,
                "排行榜暂时没有内容，稍后再试。\n"
                "👉 也可以先用 /mws <关键词> 或 /mwcat 找漫画。",
            )
            return

        text, total_pages, next_cmd = self.catalog.format_rank(section, page)
        if page > total_pages:
            total = len(section.get("items") or [])
            yield self.messaging.plain(
                event,
                f"⚠️ 第{page}页没有更多了（共 {total} 本，最多 {total_pages} 页）\n"
                f"👉 回到最后一页：/mwrank {rank_type} {total_pages}",
            )
            return
        self.pagination.remember(event, next_cmd, page, bool(next_cmd))
        yield self.messaging.plain(event, text)

    # ---------------- 域名状态 ----------------
    async def domain(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return

        args = (event.message_str or "").split()[1:]
        force = any(token.lower() in ("refresh", "update", "刷新", "更新") for token in args)
        if force:
            if not self.access.is_admin(event):
                yield self.messaging.plain(event, "⚠️ 只有管理员可以使用 /mwdomain refresh")
                return
            yield self.messaging.plain(event, "🔄 正在抓发布页并逐个校验（会实际请求每个候选域名）…")
            try:
                await self.domains.refresh("manual")
            except Exception as exc:
                yield self.messaging.plain(event, f"⚠️ 刷新失败：{type(exc).__name__}: {exc}")
                return
        else:
            # 对齐 jmdomain：默认查看前先给一条“正在获取”的中间提示。
            yield self.messaging.plain(event, "🌐 正在获取可用域名...")

        try:
            lines = ["🌐 域名状态"]
            lines.extend(self.domains.status_lines())

            valid = self.domains.hosts
            current = (
                self.client.current_domain
                if self.client is not None
                else (self.settings.domains[0] if self.settings.domains else "")
            )
            lines.append("")
            if current and (not valid or current in valid):
                lines.append(f"👉 当前使用：{current}")
            elif valid:
                lines.append(f"👉 当前使用 {current} 不可用，建议改成 {valid[0]}（配置 domain，保存后重载）")
            else:
                lines.append("⚠️ 没有校验通过的域名：站点可能整体换域名，或网络被拦，先手动打开发布页确认。")

            if self.domains.notes:
                lines.append("📡 " + "；".join(self.domains.notes))

            custom = list(getattr(self.settings, "custom_domains", []) or [])
            if custom:
                lines.append(f"⚙️ 你配置的自定义域名：{', '.join(custom)}")

            lines.append("")
            lines.append("说明：发布页候选必须能返回漫蛙页面才算可用；"
                         "只会 302 到 Google 的域名会被判为不可用，不会写进域名池。")
            lines.append("手动刷新：/mwdomain refresh")
            lines.append("发布页：https://fuwbp.cc/mw666 ｜ https://mwmissing1.cc")
            yield self.messaging.plain(event, "\n".join(lines))
        except Exception as exc:
            yield self.messaging.plain(
                event, f"⚠️ 获取域名状态失败：{type(exc).__name__}: {exc}"
            )
