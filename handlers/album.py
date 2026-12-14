"""详情与话列表。"""

import asyncio
from pathlib import Path
from urllib.parse import urlsplit

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, MessageChain


class AlbumHandler:
    def __init__(self, settings, access, catalog, client, messaging, pagination):
        self.settings = settings
        self.access = access
        self.catalog = catalog
        self.client = client
        self.messaging = messaging
        self.pagination = pagination

    @staticmethod
    def _normalize_id(value: str) -> str:
        """对齐 jmv：去掉 MW/A 前缀后必须是纯数字。"""
        raw = str(value or "").strip()
        if raw.lower().startswith("mw"):
            raw = raw[2:].strip()
        if raw.lower().startswith("a"):
            raw = raw[1:].strip()
        return raw if raw.isdigit() else ""

    async def _chapter_hint(self, raw: str, compact: bool = False) -> str:
        """把“章节 ID 当成书号”的误用讲清楚，并给出所属漫画。"""
        if not raw.isdigit() or self.client is None:
            return ""
        try:
            context = await self.client.chapter_context(raw)
        except Exception:
            return ""
        book_id = context.get("book_id") or ""
        if not book_id:
            return ""
        chapter_title = context.get("chapter_title") or ""
        index = context.get("chapter_index") or 0
        title = context.get("title") or ""
        if compact:
            lines = [
                f"❌ MW{raw} 看起来是章节ID，不是漫画ID。",
                f"该话所属漫画：MW{book_id}",
                f"请用 /mw {raw} 下载该话，或用 /mwv {book_id} 查看漫画。",
            ]
            return "\n".join(lines)
        lines = [
            f"❌ MW{raw} 是章节ID，不是漫画ID（/book/{raw} 本身是 200 的空壳页，"
            "所以之前提示“可能已下架”是误报）",
        ]
        if title:
            lines.append(f"📖 所属漫画：{title}（MW{book_id}）")
        if index:
            label = f"第{index}话"
            lines.append(f"📄 该话：{label} {chapter_title}".rstrip())
        lines.append(f"👉 看漫画详情：/mwv {book_id}")
        lines.append(f"👉 只下这一话：/mw {raw}")
        return "\n".join(lines)

    async def view(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        args = (event.message_str or "").split()
        if len(args) < 2:
            yield self.messaging.plain(
                event,
                "用法：/mwv <漫画ID> [-author] [-tag] [-pic]\n"
                "示例：/mwv 552481　/mwv 552481 -author -pic\n"
                "-author 不带作者 | -tag 不带标签 | -pic 不发封面",
            )
            return
        raw = self._normalize_id(args[1])
        if not raw:
            yield self.messaging.plain(
                event,
                f"❌ 漫画ID必须是数字：{args[1]}\n"
                "示例：/mwv 552481 或 /mwv 552481 -author -pic\n"
                "章节ID 请用 /mw <章节id> 下载。",
            )
            return
        display_id = raw
        valid_options = {
            "-author": "不带作者",
            "-tag": "不带标签",
            "-pic": "不发封面",
        }
        unknown = [token for token in args[2:] if token.lower() not in valid_options]
        if unknown:
            yield self.messaging.plain(
                event,
                f"❌ 无法识别的选项：{', '.join(unknown)}\n"
                "可用选项：-author 不带作者 | -tag 不带标签 | -pic 不发封面",
            )
            return
        options = {token.lower() for token in args[2:]}
        label_text = "、".join(
            label for option, label in valid_options.items() if option in options
        )
        suffix = f"（{label_text}）" if label_text else ""
        yield self.messaging.plain(event, f"🔍 查询 MW{display_id} ...{suffix}")

        try:
            comic = await self.catalog.detail(raw)
        except Exception as exc:
            hint = await self._chapter_hint(raw, compact=True)
            yield self.messaging.plain(event, hint or self.catalog.view_error(exc))
            return

        # 和 jmcomic 的 jmv 一致：只为前 10 话补页数，结果写 metadata 复用
        try:
            await self.catalog.enrich_chapter_pages(comic, comic.chapters[:10], start_index=1)
            self.catalog.schedule_page_prefetch(comic, comic.chapters, 10, 10)
        except Exception as exc:
            logger.warning(f"补齐话页数失败: {exc}")

        yield self.messaging.plain(
            event,
            self.catalog.format_detail(
                comic,
                show_author="-author" not in options,
                show_tags="-tag" not in options,
            ),
        )
        if getattr(self.settings, "send_cover", True) and "-pic" not in options:
            async for message in self._send_cover(event, comic):
                yield message

    async def _send_cover(self, event, comic):
        """封面存到本插件自己的 downloads/MW{id}，转 PDF 发送；PDF 发完即删。"""
        if not comic.cover:
            return
        suffix = Path(urlsplit(comic.cover).path).suffix or ".webp"
        cover_dir = self.settings.download_dir / f"MW{comic.id}"
        cover_path = cover_dir / f"cover{suffix}"
        cover_pdf = self.settings.data_dir / f"MW{comic.id}_封面.pdf"
        try:
            cover_dir.mkdir(parents=True, exist_ok=True)
            for old in cover_dir.glob("cover.*"):
                old.unlink(missing_ok=True)
            cover_pdf.unlink(missing_ok=True)
            await self.client.download_static(comic.cover, cover_path)

            def image_to_pdf():
                from PIL import Image

                with Image.open(cover_path) as img:
                    img.convert("RGB").save(cover_pdf, "PDF", resolution=150.0)

            await asyncio.to_thread(image_to_pdf)
            yield self.messaging.file(event, cover_pdf)
        except Exception as exc:
            logger.warning(f"封面下载/转换失败（MW{comic.id}）: {exc}")
        finally:
            cover_pdf.unlink(missing_ok=True)

    async def chapter_list(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        args = (event.message_str or "").split()
        if len(args) < 2:
            yield self.messaging.plain(
                event,
                "用法：/mwlist <漫画ID> [页码]\n"
                "示例：/mwlist 552481　/mwlist 552481 2",
            )
            return
        raw = self._normalize_id(args[1])
        if not raw:
            yield self.messaging.plain(
                event,
                f"❌ 漫画ID必须是数字：{args[1]}\n"
                "示例：/mwlist 552481 2\n"
                "章节ID请用 /mw <章节id> 下载",
            )
            return
        if len(args) > 3:
            yield self.messaging.plain(event, "用法：/mwlist <漫画ID> [页码]\n页码只能填一个")
            return
        page = 1
        if len(args) >= 3:
            if not args[2].isdigit() or int(args[2]) < 1:
                yield self.messaging.plain(
                    event, f"⚠️ 页码必须是大于 0 的整数\n用法：/mwlist {raw} [页码]"
                )
                return
            page = int(args[2])
        display_id = raw
        yield self.messaging.plain(event, f"📚 获取 MW{display_id} 的话列表...")

        try:
            comic = await self.catalog.detail(raw)
        except Exception as exc:
            hint = await self._chapter_hint(raw, compact=True)
            yield self.messaging.plain(event, hint or self.catalog.list_error(exc))
            return

        if comic.chapter_count <= 0:
            yield self.messaging.plain(
                event,
                f"⚠️ MW{comic.id} 没有话列表。\n"
                "请检查 ID 是否正确；如果是章节ID，请用 /mw <章节id> 下载。",
            )
            return

        per_page = max(1, int(self.settings.per_page))
        total_pages = max(1, (comic.chapter_count + per_page - 1) // per_page)
        if page > total_pages:
            yield self.messaging.plain(
                event,
                f"⚠️ MW{comic.id} 共 {comic.chapter_count} 话，只有 {total_pages} 页，"
                f"已到最后一页（/mwlist {comic.id} {total_pages}）",
            )
            return

        start = (page - 1) * per_page
        chunk = comic.chapters[start:start + per_page]
        try:
            await self.catalog.enrich_chapter_pages(comic, chunk, start_index=start + 1)
            self.catalog.schedule_page_prefetch(comic, comic.chapters, start + per_page, per_page)
        except Exception as exc:
            logger.warning(f"补齐话页数失败: {exc}")

        text, _total_pages, next_cmd = self.catalog.chapter_page(comic, page)
        components = self.messaging.build_chain(event, "mwlist", text)

        # 直接发送，便于捕获 QQ 的“消息内容违规”；再用日志兜底检测静默拦截
        mark = self.messaging.log_pos()
        try:
            await event.send(MessageChain(chain=components))
        except Exception as send_err:
            violation = self.messaging.is_violation_error(
                send_err
            ) or self.messaging.log_has_violation(mark)
            if violation:
                yield self.messaging.plain(
                    event,
                    "⚠️ 话列表被 QQ 判定为消息内容违规，已拦截。\n"
                    "标题已做敏感词转拼音；可以换一页重试，或用 /mwv <漫画ID> -pic 看详情。",
                )
            else:
                logger.warning(f"mwlist 发送失败: {send_err}")
                yield self.messaging.plain(event, f"❌ 话列表发送失败：{send_err}")
            return

        # 给平台发送/日志落盘留一点时间，再检查是否静默拦截
        await asyncio.sleep(1.5)
        if self.messaging.log_has_violation(mark):
            yield self.messaging.plain(
                event,
                "⚠️ 日志检测到话列表触发了“消息内容违规”，可能已被 QQ 拦截。\n"
                "可以换一页重试，标题已做敏感词转拼音。",
            )
            return

        # 最后一页也保留会话，便于 /mwnext 区分“没有列表”和“已经是最后一页”
        session_next = next_cmd or f"/mwlist {comic.id} {page + 1}"
        self.pagination.remember(
            event, session_next, page, bool(next_cmd), total_pages=_total_pages
        )
