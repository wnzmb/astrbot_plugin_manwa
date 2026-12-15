"""下载：/mw（PDF）、/mwzip（ZIP）、/mwstop、/mwnow。

流程对齐 jmcomic 的 `handlers/download.py` + `services/download_runner.py`：
目标识别 → 话/页段选择 → 按话下载（重试/部分成功）→ 分册规划 →
限额预检（带续传命令）→ 打包发送（页段去重）→ 收尾汇总。
"""

from __future__ import annotations

import asyncio
import time

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent

from ..core.client import ManwaError, normalize_id
from ..core.models import Chapter, Comic
from ..services.selection import (
    expand_page_units,
    format_index_ranges,
    normalize_selected_ranges,
    pack_units,
    parse_page_range,
    resume_expr,
    select_chapters,
)
from .system import build_help


def canonical_target(raw) -> str:
    """目标在提示/去重里的规范形式：优先数字 ID，取不到时保留原文。"""
    text = str(raw or "").strip()
    return normalize_id(text) or text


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
        progress,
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
        self.progress = progress
        self.messaging = messaging
        self.history = history
        self.quota = quota

    # ---------------- 参数 ----------------
    @staticmethod
    def parse_args(args: list[str]) -> list[dict]:
        """解析 `/mw <目标...> [-c 话/页段] [-latest N]`。

        `-c` / `-latest` 作用于**它前面最近的一个目标**；写在所有目标之后时
        作为默认值应用到没有单独指定的目标。因此下面两种都成立：

        - `mw 5203,47471 -c 1-2`        两本都下 1-2 话
        - `mw 5203 -c 1-2 47471 -c 5:1-10`  第一本 1-2 话，第二本第 5 话 1-10 页
        """
        items: list[dict] = []
        default_expr = ""
        default_latest = 0
        pending: list[dict] = []  # 最近一个目标 token 产生的条目（逗号组可能多条）
        index = 1
        while index < len(args):
            token = args[index]
            if token in ("-c", "--chapter", "--chapters"):
                if index + 1 >= len(args):
                    raise ValueError("-c 后面需要填写话或页段，例如 -c 31-40 或 -c 5:201-400")
                value = args[index + 1]
                if pending:
                    for item in pending:
                        if item["latest"]:
                            raise ValueError("-c 和 -latest 不能同时用在一个目标上")
                        item["expr"] = value
                else:
                    if any(item["latest"] for item in items):
                        raise ValueError("-c 和 -latest 不能同时使用")
                    default_expr = value
                pending = []
                index += 2
                continue
            if token in ("-latest", "--latest"):
                if index + 1 >= len(args):
                    raise ValueError("-latest 后面需要填写话数，例如 -latest 5")
                raw = str(args[index + 1]).strip()
                if not raw.isdigit() or int(raw) <= 0:
                    raise ValueError("-latest 需要大于 0 的整数，例如 -latest 5")
                if pending:
                    for item in pending:
                        if item["expr"]:
                            raise ValueError("-c 和 -latest 不能同时用在一个目标上")
                        item["latest"] = int(raw)
                else:
                    if any(item["expr"] for item in items):
                        raise ValueError("-c 和 -latest 不能同时使用")
                    default_latest = int(raw)
                pending = []
                index += 2
                continue
            if token.startswith("-"):
                raise ValueError(f"无法识别的选项：{token}")
            pending = []
            for part in token.split(","):
                part = part.strip()
                if not part:
                    continue
                item = {"target": part, "expr": "", "latest": 0}
                items.append(item)
                pending.append(item)
            index += 1

        if default_expr and default_latest:
            raise ValueError("-c 和 -latest 不能同时使用")
        for item in items:
            if not item["expr"] and not item["latest"]:
                item["expr"] = default_expr
                item["latest"] = default_latest
        return items

    @staticmethod
    def target_label(index: int, total: int, raw: str) -> str:
        """单目标提示前缀：使用规范化 ID，避免 MWMW123 / MWabc123。"""
        return f"[{index}/{total}] MW{canonical_target(raw)}"

    @staticmethod
    def dedupe_items(items: list[dict]) -> list[dict]:
        """按规范化 ID + 选择表达式去重，避免 MW123 / 123 重复下载。"""
        deduped: list[dict] = []
        seen: set[tuple[str, str, int]] = set()
        for item in items:
            key = (
                canonical_target(item["target"]).lower(),
                item["expr"],
                int(item["latest"] or 0),
            )
            if key in seen:
                continue
            seen.add(key)
            deduped.append(item)
        return deduped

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
        if len(args) < 2 or args[1].lower() == "help":
            yield self.messaging.plain(event, build_help(self.settings))
            return

        try:
            items = self.parse_args(args)
        except ValueError as exc:
            yield self.messaging.plain(event, f"⚠️ {exc}")
            return
        if not items:
            yield self.messaging.plain(
                event,
                "❌ 未解析到有效 ID。\n"
                "示例：/mw 5203 -c 1　或　/mw 31530507",
            )
            return

        items = self.dedupe_items(items)
        targets = [item["target"] for item in items]

        max_targets = max(0, int(getattr(self.settings, "max_batch_targets", 0) or 0))
        if max_targets and len(targets) > max_targets:
            yield self.messaging.plain(
                event,
                f"❌ 一次最多处理 {max_targets} 个目标，当前 {len(targets)} 个。\n"
                "请拆分命令后重试，或在插件配置中调整 max_batch_targets。",
            )
            return

        user_id = str(event.get_sender_id())
        task = asyncio.current_task()
        if task is not None:
            self.state.download_tasks.setdefault(user_id, set()).add(task)
        self.progress.set_active(user_id, task)

        message_budget = self.messaging.message_budget(event)
        sent_messages = 0
        fmt_label = "PDF" if output_format == "pdf" else "ZIP"
        try:
            yield self.messaging.plain(
                event,
                f"⬇️ 开始下载：{len(targets)} 个目标，输出 {fmt_label}。"
                "发送 /mwnow 查看当前进度。",
            )
            sent_messages += 1

            success = 0
            failed: list[str] = []
            total_files = 0
            total_bytes = 0
            sent_ranges: dict = {}
            quota_stopped = False

            for target_index, item in enumerate(items):
                if quota_stopped:
                    break
                raw = item["target"]
                label = self.target_label(target_index + 1, len(items), raw)
                result = {
                    "sent": 0,
                    "failed": 0,
                    "files": 0,
                    "bytes": 0,
                    "title": "",
                    "id": canonical_target(raw),
                }
                try:
                    async for message in self._download_target(
                        event, raw, label, output_format,
                        item["expr"], item["latest"], sent_ranges, result,
                    ):
                        sent_messages += 1
                        yield message
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.exception(f"下载目标 {raw} 失败")
                    result["failed"] += 1
                    sent_messages += 1
                    yield self.messaging.plain(
                        event, f"❌ {label} 处理失败：{type(exc).__name__}: {exc}"
                    )
                total_files += result["files"]
                total_bytes += result["bytes"]
                if result["files"] or result.get("skipped_dup"):
                    success += 1
                if result["failed"] and not result["files"]:
                    failed.append(canonical_target(raw))
                elif result["failed"]:
                    failed.append(f"{canonical_target(raw)}(部分话失败)")
                if result.get("quota_stopped"):
                    quota_stopped = True

            final_lines: list[str] = []
            if not quota_stopped:
                quota_status = await self.quota.status_text_async()
                final_lines.append(
                    f"📊 下载完成：成功 {success}/{len(targets)} 个目标，"
                    f"发送 {total_files} 个文件，总计 {total_bytes / 1024 / 1024:.1f}MB\n"
                    f"{quota_status}"
                )
            if failed:
                final_lines.append(f"⚠️ 失败目标：{', '.join(failed)}")
            if final_lines and (
                message_budget is None or sent_messages + total_files < message_budget
            ):
                yield self.messaging.plain(event, "\n".join(final_lines))
            elif final_lines:
                logger.info(
                    "QQ 被动消息预算已用尽，省略下载收尾汇总：%s",
                    " | ".join(final_lines),
                )
        except asyncio.CancelledError:
            # 与 jmstop 一致：停止确认由 stop() 发，下载协程退出时再补一条。
            yield self.messaging.plain(event, "⏹️ 当前下载已停止")
        finally:
            tasks = self.state.download_tasks.get(user_id)
            if tasks is not None:
                tasks.discard(task)
                if not tasks:
                    self.state.download_tasks.pop(user_id, None)
            self.progress.clear(user_id, task)

    # ---------------- 目标识别 ----------------
    @staticmethod
    def _resolve_failure(target: str, comic_error, chapter_error):
        """两种探测都失败时保留错误等级：网络失败优先，其次查无。"""
        for exc in (comic_error, chapter_error):
            if isinstance(exc, ManwaError) and "源站不可达" in str(exc):
                return exc
        return ManwaError(f"未取到书号或章节 {target}")

    async def _resolve(self, target: str) -> tuple[Comic, Chapter | None]:
        comic_error = None
        try:
            comic = await self.catalog.detail(target)
            return comic, None
        except Exception as exc:
            comic_error = exc

        try:
            context = await self.client.chapter_context(target)
        except Exception as exc:
            chapter_error = exc
        else:
            comic = Comic(
                id=context.get("book_id") or canonical_target(target),
                title=context.get("title") or f"章节 {target}",
            )
            chapter = Chapter(
                id=canonical_target(target),
                title=context.get("chapter_title") or context.get("title", ""),
                index=context.get("chapter_index") or 1,
            )
            comic.chapters = [chapter]
            return comic, chapter

        raise self._resolve_failure(target, comic_error, chapter_error) from chapter_error

    async def _yield_file(self, event, output, note):
        """发送单个产物；发送异常/被取消时退还已扣额度。"""
        try:
            yield self.messaging.file(event, output, note)
        except BaseException:
            try:
                self.quota.release(1)
            except Exception as exc:  # 退额度失败不能掩盖原始发送异常
                logger.warning(f"退还文件额度失败：{exc}")
            raise

    async def _download_target(
        self, event, raw, label, output_format, expr, latest, sent_ranges, result
    ):
        user_id = str(event.get_sender_id())
        try:
            comic, chapter_only = await self._resolve(raw)
        except Exception as exc:
            result["failed"] += 1
            reason = self.catalog.view_error(exc)
            if reason.startswith("❌ "):
                reason = reason[2:]
            if reason.startswith("查询失败："):
                reason = reason[len("查询失败："):]
            yield self.messaging.plain(event, f"❌ {label} 识别失败：{reason}")
            return

        result["id"] = comic.id
        result["title"] = comic.title

        # ---- 选择话 / 页段 ----
        if chapter_only is not None:
            if latest:
                result["failed"] += 1
                yield self.messaging.plain(
                    event,
                    f"⚠️ {label} -latest 仅支持漫画ID，不支持单章节ID",
                )
                return
            page_range = None
            if expr:
                # 章节目标不看「第几话」前缀，只取冒号后的页段：
                # -c 1:201-400 与 -c 201-400 都按页段处理
                raw_page = expr.rsplit(":", 1)[-1].rsplit("：", 1)[-1].strip()
                notes: list[str] = []
                page_range = parse_page_range(raw_page, notes) if raw_page else None
                if notes:
                    yield self.messaging.plain(event, "⚠️ 页码提示：" + "；".join(notes))
                if page_range is None:
                    yield self.messaging.plain(
                        event,
                        "⚠️ 单章节目标只支持页段写法，例如 -c 1:201-400 或 -c 201-400",
                    )
            selected = [(chapter_only.index or 1, chapter_only, page_range)]
        elif expr:
            selected, invalid, notes = select_chapters(comic, expr)
            if notes:
                yield self.messaging.plain(event, "⚠️ 话提示：" + "；".join(notes))
            if invalid:
                yield self.messaging.plain(event, f"⚠️ 忽略无效话/页段序号：{', '.join(invalid)}")
        elif latest:
            selected = [
                (chapter.index, chapter, None)
                for chapter in comic.chapters[-latest:]
            ]
        else:
            selected = [
                (chapter.index, chapter, None)
                for chapter in comic.chapters
            ]

        if not selected:
            result["failed"] += 1
            chapter_count = comic.chapter_count
            hint = f"共 {chapter_count} 话" if chapter_count else "话列表为空"
            yield self.messaging.plain(
                event,
                f"⚠️ {label} 没有选中任何话（{hint}）\n"
                f"👉 查看话列表：/mwlist {comic.id}",
            )
            return

        # ---- 下载：页段请求只拉 1..最大结束页 ----
        max_pages: dict[str, int] = {}
        unlimited: set[str] = set()
        for _index, chapter, page_range in selected:
            if page_range is None or page_range[1] is None:
                unlimited.add(chapter.id)
            else:
                max_pages[chapter.id] = max(max_pages.get(chapter.id, 0), int(page_range[1]))
        for chapter_id in unlimited:
            max_pages.pop(chapter_id, None)

        chapters: list[Chapter] = []
        seen_ids: set[str] = set()
        for _index, chapter, _range in selected:
            if chapter.id not in seen_ids:
                seen_ids.add(chapter.id)
                chapters.append(chapter)

        self.progress.update(
            user_id,
            book_id=comic.id,
            title=comic.title,
            done=0,
            total=0,
            chapters_done=0,
            chapters_total=len(chapters),
            stage="downloading",
        )

        expected_total = 0
        pages_done = 0
        failed_chapters = 0
        chapters_done = 0
        photo_threads = max(1, int(getattr(self.settings, "photo_threads", 2) or 2))
        chapter_semaphore = asyncio.Semaphore(photo_threads)
        chapter_progress: dict[str, tuple[int, int]] = {}

        def publish_progress():
            self.progress.update(
                user_id,
                done=pages_done,
                total=max(expected_total, pages_done),
                chapters_done=chapters_done,
            )

        def account_progress(chapter_id: str, done: int, total: int):
            nonlocal pages_done, expected_total
            prev_done, prev_total = chapter_progress.get(chapter_id, (0, 0))
            if total > prev_total:
                expected_total += total - prev_total
            if done > prev_done:
                pages_done += done - prev_done
            chapter_progress[chapter_id] = (max(done, prev_done), max(total, prev_total))
            publish_progress()

        async def download_one(position: int, chapter: Chapter):
            nonlocal chapters_done, failed_chapters
            max_page = max_pages.get(chapter.id)
            if self.cache.chapter_complete(
                comic.id, chapter.id, chapter.index, max_page=max_page
            ):
                files = self.cache.chapter_image_paths(comic.id, chapter.id, chapter.index)
                if max_page:
                    files = files[: int(max_page)]
                account_progress(chapter.id, len(files), len(files))
                chapters_done += 1
                publish_progress()
                return position, chapter, files, False, len(files), None

            def on_progress(done, total):
                account_progress(chapter.id, done, total)

            try:
                async with chapter_semaphore:
                    files, partial, total = await self.downloader.ensure_chapter(
                        comic, chapter, max_page=max_page, on_progress=on_progress
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                chapters_done += 1
                failed_chapters += 1
                publish_progress()
                return position, chapter, [], False, 0, exc

            # 缓存命中或异常路径可能没有触发回调，这里补齐一次总量。
            account_progress(chapter.id, len(files), total)
            chapters_done += 1
            publish_progress()
            return position, chapter, files, partial, total, None

        tasks = [
            asyncio.create_task(download_one(position, chapter))
            for position, chapter in enumerate(chapters, start=1)
        ]
        results = await asyncio.gather(*tasks)
        results.sort(key=lambda item: item[0])

        for _position, chapter, files, partial, total, exc in results:
            if exc is not None:
                result["failed"] += 1
                yield self.messaging.plain(
                    event,
                    f"❌ 第{chapter.index}话下载失败：{exc}\n"
                    "已下载的图片会保留缓存，重发命令可续传。",
                )
                continue
            if partial:
                yield self.messaging.plain(
                    event,
                    f"⚠️ 第{chapter.index}话只拿到 {len(files)}/{total} 页，"
                    "先按已下载页发送；缺失图片可重跑命令补齐。",
                )

        if failed_chapters and failed_chapters == len(chapters):
            return

        try:
            self.cache.save_meta(comic)
        except Exception:
            pass

        selected, range_notes = normalize_selected_ranges(comic, selected, self.cache)
        if range_notes:
            yield self.messaging.plain(event, "⚠️ 页码提示：" + "；".join(range_notes))
        if not selected:
            result["failed"] += 1
            yield self.messaging.plain(event, f"⚠️ {label} 没有可用的话页段")
            return

        # ---- 分册规划 + 本批次页段去重 ----
        page_limit = (
            int(self.settings.pdf_page_limit)
            if output_format == "pdf"
            else int(self.settings.zip_page_limit or 0)
        )
        units = expand_page_units(comic, selected, self.cache, page_limit)
        units, duplicate_indexes = self.downloader.filter_duplicate_units(units, sent_ranges)
        if duplicate_indexes:
            yield self.messaging.plain(
                event,
                f"ℹ️ {label} 第{format_index_ranges(duplicate_indexes)}话已在本批次发送过，跳过重复文件",
            )
        if not units:
            if duplicate_indexes:
                result["skipped_dup"] = True
            else:
                result["failed"] += 1
                yield self.messaging.plain(event, f"⚠️ {label} 没有可用的话页段")
            return

        if output_format == "pdf":
            groups = pack_units(units, max_pages=self.settings.pdf_page_limit)
        else:
            groups = pack_units(
                units,
                max_pages=self.settings.zip_page_limit or None,
                max_units=self.settings.zip_group_size,
            )

        total_pages = sum(unit.pages for unit in units)
        self.progress.update(
            user_id, done=pages_done, total=max(total_pages, pages_done), stage="packaging"
        )

        target_sent = 0
        target_bytes = 0
        for group_index, group in enumerate(groups):
            quota = await self.quota.file_quota_async()
            if self.quota.quota_reached(quota):
                message = self.quota.block_text(len(groups) - group_index)
                remaining = resume_expr(groups[group_index:])
                command = "/mw" if output_format == "pdf" else "/mwzip"
                if remaining:
                    message += f"\n稍后继续：{command} {raw} -c {remaining}"
                yield self.messaging.plain(event, message)
                result["quota_stopped"] = True
                break

            entries = []
            for unit in group:
                folder = self.cache.chapter_dir(comic.id, unit.chapter.id, unit.index)
                images = self.cache.images(folder)
                if not images:
                    try:
                        images, _partial, _total = await self.downloader.ensure_chapter(
                            comic, unit.chapter, max_page=unit.end
                        )
                    except Exception as exc:
                        logger.warning(f"第{unit.index}话补下载失败：{exc}")
                        images = []
                if not images:
                    result["failed"] += 1
                    continue
                unit = unit.clamped(len(images))
                start = max(1, unit.start)
                end = min(unit.end, len(images))
                if end < start:
                    result["failed"] += 1
                    continue
                entries.append((unit, folder, images[start - 1:end]))

            if not entries:
                yield self.messaging.plain(event, f"⚠️ {label} 第{group[0].index}话没有图片")
                continue

            stem = self.packaging.safe_stem(self.packaging.file_stem_for_entries(comic, entries))
            output = self.settings.zip_dir / f"{stem}.{output_format}"
            source_dirs = [folder for _unit, folder, _images in entries]
            metadata_path = self.cache.meta_path(comic.id)
            if metadata_path.is_file():
                source_dirs.append(metadata_path)

            cover_text = (
                self.packaging.info_text(comic, entries)
                if self.settings.include_info_page
                else None
            )
            try:
                if output_format == "pdf":
                    pdf_metadata = {
                        "title": f"{comic.title} P{entries[0][0].index:03d}"
                        + (f"-P{entries[-1][0].index:03d}" if len(entries) > 1 else ""),
                        "author": comic.author or "漫蛙",
                        "subject": f"MW{comic.id}",
                        # img2pdf 的 keywords 必须传 list（传字符串会按字符拆开，BUG-011）
                        "keywords": [str(tag) for tag in (comic.tags or [])[:8] if str(tag).strip()],
                    }
                    built = await asyncio.to_thread(
                        self.packaging.build_pdf,
                        entries,
                        output,
                        comic,
                        source_dirs,
                        pdf_metadata,
                        cover_text,
                    )
                else:
                    zip_entries = [
                        (images, self.packaging.zip_arc_dir(unit))
                        for unit, _folder, images in entries
                    ]
                    built = await asyncio.to_thread(
                        self.packaging.build_zip,
                        zip_entries,
                        output,
                        source_dirs,
                        cover_text,
                    )
            except Exception as exc:
                yield self.messaging.plain(event, f"❌ 生成文件失败：{type(exc).__name__}: {exc}")
                result["failed"] += len(group)
                continue

            if not built or not output.exists():
                yield self.messaging.plain(event, "❌ 生成文件失败（没有可用图片）")
                result["failed"] += len(group)
                continue

            # 发送前在锁内原子扣减额度，避免“预检通过 → 并发记账”超发；
            # 打包失败不会走到这里，因此不需要回滚。
            allowed, _reason = await self.quota.consume_async(1)
            if not allowed:
                message = self.quota.block_text(len(groups) - group_index)
                remaining = resume_expr(groups[group_index:])
                command = "/mw" if output_format == "pdf" else "/mwzip"
                if remaining:
                    message += f"\n稍后继续：{command} {raw} -c {remaining}"
                yield self.messaging.plain(event, message)
                result["quota_stopped"] = True
                break

            size_mb = output.stat().st_size / 1024 / 1024
            for unit, _folder, _images in entries:
                self.downloader.add_sent_ranges(
                    sent_ranges, unit.chapter.id, unit.start, unit.end
                )
            target_sent += 1
            target_bytes += output.stat().st_size
            result["files"] += 1
            result["bytes"] += output.stat().st_size
            sender = self._yield_file(
                event, output, f"📎 {output.name}（{size_mb:.1f}MB）\n"
            )
            try:
                async for item in sender:
                    yield item
            finally:
                await sender.aclose()
            try:
                output.unlink(missing_ok=True)
            except Exception:
                pass
            if self.settings.send_interval:
                await asyncio.sleep(self.settings.send_interval)

        if target_sent:
            await asyncio.to_thread(
                self.history.add,
                user_id,
                {
                    "id": comic.id,
                    "title": comic.title,
                    "chapters": len({unit.index for unit in units}),
                    "pages": total_pages,
                    "files": target_sent,
                    "size_mb": round(target_bytes / 1024 / 1024, 1),
                    "time": time.strftime("%Y-%m-%d %H:%M"),
                },
            )

    # ---------------- 进度 / 停止 ----------------
    async def now(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return

        if _wants_all(event):
            if not self.access.is_admin(event):
                yield self.messaging.plain(event, "⚠️ 只有管理员可以使用 /mwnow -all")
                return
            entries = list(self.progress.iter_active())
            if not entries:
                yield self.messaging.plain(
                    event, "当前没有任何用户正在下载。\n👉 查看自己的进度：/mwnow"
                )
                return
            lines = [f"📊 全部成员当前下载（{len(entries)} 个）"]
            for user_id, state in entries[:20]:
                lines.append(f"👤 用户 {user_id}")
                lines.append(f"  {self._progress_line(state)}")
            if len(entries) > 20:
                lines.append(f"…还有 {len(entries) - 20} 个用户未显示")
            yield self.messaging.plain(event, "\n".join(lines))
            return

        state = self.progress.get_active(event.get_sender_id())
        if not state:
            yield self.messaging.plain(
                event,
                "当前还没有下载。\n"
                "👉 开始下载：/mw <书号>（或 /mw <书号> -c 1 只下第 1 话）",
            )
            return
        yield self.messaging.plain(event, f"📊 {self._progress_line(state)}")

    @staticmethod
    def _progress_line(state: dict) -> str:
        book_id = state.get("book_id") or ""
        title = state.get("title") or ""
        done = max(0, int(state.get("done") or 0))
        total = max(0, int(state.get("total") or 0))
        stage = state.get("stage") or "downloading"
        if not book_id:
            return "正在识别漫画，请稍候"
        prefix = f"MW{book_id}《{title}》"
        if stage == "packaging":
            return f"{prefix}：正在打包（已下载 {done} 页）"
        if total > 0:
            done = min(done, total)
            return f"{prefix}：已完成 {done}/{total} 页，未完成 {total - done} 页"
        return f"{prefix}：已完成 {done} 页，总页数统计中"

    async def stop(self, event: AstrMessageEvent):
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        if _wants_all(event):
            if not self.access.is_admin(event):
                yield self.messaging.plain(event, "⚠️ 只有管理员可以使用 /mwstop -all")
                return
            groups = self.progress.all_tasks()
            if not groups:
                yield self.messaging.plain(
                    event,
                    "当前没有任何用户正在下载。\n👉 查看自己的进度：/mwnow",
                )
                return
            total = 0
            for _user_id, tasks in groups:
                for task in tasks:
                    task.cancel()
                    total += 1
            yield self.messaging.plain(
                event, f"⏹️ 已请求停止 {total} 个下载任务（{len(groups)} 个用户）"
            )
            return

        tasks = self.progress.tasks(event.get_sender_id())
        if not tasks:
            yield self.messaging.plain(
                event,
                "当前没有正在进行的下载。\n"
                "👉 开始下载：/mw <书号>；查看进度：/mwnow",
            )
            return
        for task in tasks:
            task.cancel()
        yield self.messaging.plain(event, f"⏹️ 已请求停止 {len(tasks)} 个下载任务")


def _wants_all(event) -> bool:
    return any(
        token.lower() in ("-all", "all")
        for token in (event.message_str or "").split()[1:]
    )
