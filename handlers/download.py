"""下载：/mw（PDF）、/mwzip（ZIP）、/mwstop、/mwnow。"""

from __future__ import annotations

import asyncio
import time

from astrbot.api.event import AstrMessageEvent

from ..core.models import Chapter, Comic
from ..services.download import SelectionError, parse_chapter_expr


class DownloadHandler:
    def __init__(
        self,
        settings,
        access,
        client,
        catalog,
        cache,
        download,
        packaging,
        state,
        messaging,
        history,
        quota,
    ):
        self.settings = settings
        self.access = access
        self.client = client
        self.catalog = catalog
        self.cache = cache
        self.downloader = download
        self.packaging = packaging
        self.state = state
        self.messaging = messaging
        self.history = history
        self.quota = quota

    # ---------------- 参数 ----------------
    @staticmethod
    def parse_args(args: list[str]) -> tuple[list[str], str, int]:
        targets: list[str] = []
        expr = ""
        latest = 0
        index = 1
        while index < len(args):
            token = args[index]
            if token in ("-c", "--chapter") and index + 1 < len(args):
                expr = args[index + 1]
                index += 2
                continue
            if token in ("-latest", "--latest") and index + 1 < len(args):
                try:
                    latest = max(0, int(args[index + 1]))
                except ValueError:
                    latest = 0
                index += 2
                continue
            for part in token.split(","):
                part = part.strip()
                if part:
                    targets.append(part)
            index += 1
        return targets, expr, latest

    # ---------------- 入口 ----------------
    async def download(self, event: AstrMessageEvent):
        async for message in self._run(event, "pdf"):
            yield message

    async def download_zip(self, event: AstrMessageEvent):
        async for message in self._run(event, "zip"):
            yield message

    async def _run(self, event: AstrMessageEvent, output_format: str):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return

        args = (event.message_str or "").split()
        command = args[0] if args else "/mw"
        if len(args) < 2 or args[1].lower() == "help":
            yield self.messaging.plain(
                event,
                f"用法：{command} <书号|章节号> [-c 话] [-latest N]\n"
                "示例：\n"
                f"  {command} 552481               整本\n"
                f"  {command} 552481 -c 1-5        第 1-5 话\n"
                f"  {command} 552481 -c 1,3,5      指定话\n"
                f"  {command} 552481 -latest 5     最新 5 话\n"
                f"  {command} 552481 -c 5:201-     第 5 话从 201 页续传\n"
                f"  {command} 31530507             只下一个章节\n"
                f"说明：PDF {self.settings.pdf_page_hint()}；ZIP {self.settings.zip_page_hint()}",
            )
            return

        targets, expr, latest = self.parse_args(args)
        if not targets:
            yield self.messaging.plain(event, "没有识别到书号/章节号")
            return
        if self.settings.max_batch_targets and len(targets) > self.settings.max_batch_targets:
            yield self.messaging.plain(
                event,
                f"一次最多 {self.settings.max_batch_targets} 个目标，当前 {len(targets)} 个",
            )
            return
        if expr and latest:
            yield self.messaging.plain(event, "-c 和 -latest 不能同时使用")
            return

        user_id = str(event.get_sender_id())
        task = asyncio.current_task()
        if task is not None:
            self.state.download_tasks.setdefault(user_id, set()).add(task)

        try:
            for target in targets:
                async for message in self._download_one(
                    event, target, expr, latest, output_format
                ):
                    yield message
        except asyncio.CancelledError:
            # 停止提示统一由 stop() 发出，这里不再重复回复
            raise
        finally:
            tasks = self.state.download_tasks.get(user_id)
            if tasks is not None:
                tasks.discard(task)
                if not tasks:
                    self.state.download_tasks.pop(user_id, None)
            self.state.clear_progress(user_id)

    # ---------------- 单个目标 ----------------
    async def _resolve(self, target: str) -> tuple[Comic, Chapter | None]:
        try:
            comic = await self.catalog.detail(target)
            return comic, None
        except Exception:
            try:
                context = await self.client.chapter_context(target)
            except Exception as exc:
                raise ValueError(f"找不到书号或章节 {target}") from exc
            comic = Comic(
                id=context.get("book_id") or str(target),
                title=context.get("title") or f"章节 {target}",
            )
            chapter = Chapter(
                id=str(target),
                title=context.get("chapter_title") or context.get("title", ""),
                index=context.get("chapter_index") or 1,
            )
            comic.chapters = [chapter]
            return comic, chapter

    async def _download_one(self, event, target: str, expr: str, latest: int, output_format: str):
        user_id = str(event.get_sender_id())
        try:
            comic, chapter_only = await self._resolve(target)
        except Exception as exc:
            yield self.messaging.plain(event, self.catalog.friendly_error(exc, "识别目标"))
            return

        try:
            if chapter_only is not None:
                chapters = [chapter_only]
                slices = {}
            elif expr:
                chapters, slices = parse_chapter_expr(expr, comic)
            elif latest > 0:
                chapters = comic.chapters[-latest:]
                slices = {}
            else:
                chapters = list(comic.chapters)
                slices = {}
        except SelectionError as exc:
            yield self.messaging.plain(event, f"⚠️ {exc}")
            return

        if not chapters:
            yield self.messaging.plain(event, "这本书没有可下载的话")
            return

        total_chapters = len(chapters)
        yield self.messaging.plain(
            event,
            f"⬇️ 开始下载《{self.messaging.text.safe_text(comic.title)}》\n"
            f"范围：P{chapters[0].index:03d} - P{chapters[-1].index:03d}，共 {total_chapters} 话\n"
            f"格式：{output_format.upper()}",
        )

        self.state.set_progress(
            user_id,
            book_id=comic.id,
            title=comic.title,
            chapters_done=0,
            chapters_total=total_chapters,
            pages_done=0,
        )

        items: list[dict] = []
        pages_done = 0
        for position, chapter in enumerate(chapters, start=1):
            self.state.set_progress(
                user_id, current=chapter.index, current_title=chapter.title
            )

            def on_progress(done: int, total: int, base=pages_done):
                self.state.set_progress(user_id, pages_done=base + done)

            try:
                await self.downloader.fetch_chapter(comic, chapter, on_progress)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                yield self.messaging.plain(
                    event,
                    f"⚠️ 第 {chapter.index} 话下载失败：{exc}\n已保存的图片会留在缓存里，重发命令可续传。",
                )
                return

            chapter_dir = self.cache.chapter_dir(comic.id, chapter.id, chapter.index)
            files = self.cache.images(chapter_dir)
            chapter_slices = slices.get(chapter.index) if slices else None
            if chapter_slices:
                selected = []
                for page_slice in chapter_slices:
                    selected.extend(page_slice.apply(files))
                files = selected
            pages_done += len(files)
            self.state.set_progress(
                user_id,
                chapters_done=position,
                pages_done=pages_done,
            )
            items.append({"chapter": chapter, "files": files})

        try:
            self.cache.save_meta(comic)
        except Exception:
            pass

        yield self.messaging.plain(event, f"📦 正在打包 {pages_done} 页…")
        try:
            if output_format == "zip":
                outputs = await asyncio.to_thread(self.packaging.build_zip, comic, items)
            else:
                outputs = await asyncio.to_thread(self.packaging.build_pdf, comic, items)
        except Exception as exc:
            yield self.messaging.plain(event, f"⚠️ 打包失败：{type(exc).__name__}: {exc}")
            return

        total_size = 0.0
        sent_files = 0
        for output in outputs:
            allowed, reason = self.quota.consume(1)
            if not allowed:
                yield self.messaging.plain(
                    event, f"⚠️ {reason}，已停止发送。剩余文件已打包，可稍后重发或调大限额。"
                )
                break
            size_mb = output.stat().st_size / 1024 / 1024
            total_size += size_mb
            sent_files += 1
            yield self.messaging.file(
                event, output, f"📎 {output.name}（{size_mb:.1f}MB）\n"
            )
            try:
                output.unlink(missing_ok=True)
            except Exception:
                pass
            if self.settings.send_interval:
                await asyncio.sleep(self.settings.send_interval)

        if sent_files:
            await asyncio.to_thread(
                self.history.add,
                user_id,
                {
                    "id": comic.id,
                    "title": comic.title,
                    "chapters": total_chapters,
                    "pages": pages_done,
                    "files": sent_files,
                    "size_mb": round(total_size, 1),
                    "time": time.strftime("%Y-%m-%d %H:%M"),
                },
            )

    # ---------------- 进度 / 停止 ----------------
    async def now(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        user_id = str(event.get_sender_id())
        if any(token.lower() in ("-all", "all") for token in (event.message_str or "").split()[1:]):
            if not self.access.is_admin(event):
                yield self.messaging.plain(event, "⚠️ 只有管理员可以使用 /mwnow -all")
                return
            if not self.state.progress:
                yield self.messaging.plain(event, "当前没有用户正在下载")
                return
            lines = [f"📊 当前下载（{len(self.state.progress)} 个用户）"]
            for key, item in list(self.state.progress.items())[:20]:
                lines.append(f"👤 {key}：{self._progress_line(item)}")
            yield self.messaging.plain(event, "\n".join(lines))
            return

        item = self.state.get_progress(user_id)
        if not item:
            yield self.messaging.plain(event, "当前还没有下载")
            return
        yield self.messaging.plain(event, "📊 " + self._progress_line(item))

    @staticmethod
    def _progress_line(item: dict) -> str:
        title = item.get("title") or ""
        chapters_done = item.get("chapters_done", 0)
        chapters_total = item.get("chapters_total", 0)
        pages_done = item.get("pages_done", 0)
        current = item.get("current")
        line = f"《{title}》话 {chapters_done}/{chapters_total}，已下载 {pages_done} 页"
        if current:
            line += f"（当前第 {current} 话）"
        return line

    async def stop(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        wants_all = any(
            token.lower() in ("-all", "all")
            for token in (event.message_str or "").split()[1:]
        )
        if wants_all:
            if not self.access.is_admin(event):
                yield self.messaging.plain(event, "⚠️ 只有管理员可以使用 /mwstop -all")
                return
            total = 0
            for tasks in list(self.state.download_tasks.values()):
                for task in list(tasks):
                    task.cancel()
                    total += 1
            yield self.messaging.plain(event, f"⏹️ 已请求停止 {total} 个下载任务")
            return
        tasks = self.state.download_tasks.get(str(event.get_sender_id()))
        if not tasks:
            yield self.messaging.plain(event, "当前没有正在进行的下载")
            return
        for task in list(tasks):
            task.cancel()
        yield self.messaging.plain(event, f"⏹️ 当前下载已停止（{len(tasks)} 个任务）")
