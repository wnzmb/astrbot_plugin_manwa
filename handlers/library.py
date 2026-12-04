"""分类浏览、下载历史、域名诊断。"""

from astrbot.api.event import AstrMessageEvent

from ..core.config import AREA_OPTIONS, END_OPTIONS, GENDER_OPTIONS, SORT_OPTIONS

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
    def __init__(self, settings, access, catalog, client, messaging, pagination, history):
        self.settings = settings
        self.access = access
        self.catalog = catalog
        self.client = client
        self.messaging = messaging
        self.pagination = pagination
        self.history_service = history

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
    async def history(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        args = (event.message_str or "").split()[1:]
        user_id = str(event.get_sender_id())

        if args and args[0].lower() == "clear":
            self.history_service.clear(user_id)
            yield self.messaging.plain(event, "🧹 下载历史已清空")
            return

        items = self.history_service.list(user_id)
        if not items:
            yield self.messaging.plain(event, "还没有下载记录。先用 /mw <书号> 下一本吧。")
            return

        page = 1
        if args and args[0].isdigit():
            page = max(1, int(args[0]))
        per_page = self.settings.per_page
        total_pages = max(1, (len(items) + per_page - 1) // per_page)
        page = min(page, total_pages)
        chunk = items[(page - 1) * per_page: page * per_page]

        lines = [f"🗂️ 下载历史 第 {page}/{total_pages} 页 · 共 {len(items)} 条"]
        for item in chunk:
            lines.append(
                f"· {item.get('time', '')} [MW{item.get('id', '')}] 《{item.get('title', '')}》"
                f"  {item.get('chapters', 0)} 话 / {item.get('pages', 0)} 页 / "
                f"{item.get('size_mb', 0)}MB"
            )
        if page < total_pages:
            lines.append("")
            lines.append(f"下一页：/mwhis {page + 1}（或发「下页」）")
        else:
            lines.append("")
            lines.append("清空：/mwhis clear")
        next_cmd = f"/mwhis {page + 1}" if page < total_pages else ""
        self.pagination.remember(event, next_cmd, page, bool(next_cmd))
        yield self.messaging.plain(event, "\n".join(lines))

    # ---------------- 域名诊断 ----------------
    async def domain(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        lines = ["🌐 域名检测"]
        notes: list[str] = []
        discovered: list[str] = []
        if self.client is not None:
            try:
                discovered, notes = await self.client.discover_domains()
            except Exception as exc:
                notes = [f"发布页读取失败（{type(exc).__name__}）"]

        def probe_block(title: str, domains: list[str]) -> bool:
            ok_any = False
            if not domains:
                return ok_any
            lines.append("")
            lines.append(title)
            for domain in domains:
                ok, detail = probe_results.get(domain, (False, "未检测"))
                if ok:
                    ok_any = True
                lines.append(f"{'✅' if ok else '❌'} {domain}  {detail}")
            return ok_any

        probe_results: dict[str, tuple[bool, str]] = {}
        targets = []
        for domain in discovered + list(self.settings.domains):
            if domain not in targets:
                targets.append(domain)
        for domain in targets:
            probe_results[domain] = await self.client.ping(domain)

        if notes:
            lines.append("📡 " + "；".join(notes))

        ok_configured = probe_block("⚙️ 配置里的域名：", list(self.settings.domains))
        new_ones = [domain for domain in discovered if domain not in self.settings.domains]
        ok_new = probe_block("📢 发布页给出的域名：", new_ones)

        lines.append("")
        if ok_new:
            best = next(domain for domain in new_ones if probe_results[domain][0])
            lines.append(f"👉 发布页有可用域名，建议把配置 domain 改成 {best}，保存后重启插件。")
        elif ok_configured:
            lines.append("✅ 配置里的域名可用，无需改动。")
        else:
            lines.append("⚠️ 全部不可用：多半是站点整体换域名或网络被墙，先手动打开发布页确认。")
        lines.append("发布页：https://fuwbp.cc/mw666 ｜ https://mwmissing1.cc")
        yield self.messaging.plain(event, "\n".join(lines))
