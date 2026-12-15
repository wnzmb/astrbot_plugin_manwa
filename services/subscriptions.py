"""订阅更新：按会话（umo）隔离，只推送新话，不自动下载。"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

from astrbot.api import logger
from astrbot.api.event import MessageChain
import astrbot.api.message_components as Comp

from ..core.client import normalize_id

# 订阅检查失败后的退避上限：即使一直失败，也每天最多试一次
FAIL_BACKOFF_CAP_SECONDS = 24 * 60 * 60


class SubscriptionError(Exception):
    """可以直接展示给用户的订阅错误。"""


class SubscriptionService:
    def __init__(self, settings, client, catalog, state, context, text, messaging=None):
        self.settings = settings
        self.client = client
        self.catalog = catalog
        self.state = state
        self.context = context
        self.text = text
        # 可选：有 messaging 时推送也走 build_chain（图片模式下多行推送转图，文本回退脱敏）
        self.messaging = messaging
        self.path: Path = settings.data_dir / "subscriptions.json"

    # ---------------- 存储 ----------------
    def _load(self) -> dict:
        try:
            if self.path.exists():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception as exc:
            logger.warning(f"读取订阅文件失败：{exc}")
        return {}

    def _save(self, data: dict) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            temp.replace(self.path)
        except Exception as exc:
            logger.warning(f"保存订阅文件失败：{exc}")

    # ---------------- 指令 ----------------
    @staticmethod
    def normalize_target(token) -> tuple[str, str]:
        """支持 123 / MW123 / A123 / P123，返回 (前缀, 数字ID)。"""
        raw = str(token or "").strip()
        if raw.startswith(("-", "+")):
            return "", ""
        prefix = ""
        lower = raw.lower()
        if lower.startswith("mw"):
            raw = raw[2:]
        elif lower.startswith("a"):
            prefix = "a"
            raw = raw[1:]
        elif lower.startswith("p"):
            prefix = "p"
            raw = raw[1:]
        target = normalize_id(raw) or raw
        if not target.isdigit() or int(target) <= 0:
            return prefix, ""
        return prefix, str(target)

    async def _chapter_parent(self, chapter_id: str) -> str:
        if not chapter_id or self.client is None:
            return ""
        try:
            context = await self.client.chapter_context(chapter_id)
        except Exception:
            return ""
        parent = str(context.get("book_id") or "")
        if parent and parent != str(chapter_id):
            return parent
        return ""

    async def _chapter_error(self, book_id: str):
        parent = await self._chapter_parent(book_id)
        if parent:
            return SubscriptionError(
                f"❌ MW{book_id} 是章节ID，不能订阅。\n"
                f"所属漫画：MW{parent}\n"
                f"请用 /mwsub {parent} 订阅整本更新。"
            )
        return SubscriptionError(f"❌ MW{book_id} 是章节ID，不能订阅。请改用所属漫画ID。")

    async def add(self, umo: str, raw: str) -> str:
        prefix, book_id = self.normalize_target(raw)
        if not book_id:
            raise SubscriptionError(f"❌ 漫画ID必须是大于 0 的数字：{raw}")
        if prefix == "p":
            raise await self._chapter_error(book_id)

        try:
            comic = await self.catalog.detail(book_id)
        except Exception:
            # /book/{章节ID} 可能返回空壳页；再按章节页探测一次，给出所属漫画。
            parent = await self._chapter_parent(book_id)
            if parent:
                raise await self._chapter_error(book_id)
            raise

        if not comic.chapters:
            parent = await self._chapter_parent(book_id)
            if parent:
                raise await self._chapter_error(book_id)
            raise SubscriptionError(f"⚠️ MW{book_id} 没有话列表，暂时无法订阅")

        data = self._load()
        books = data.setdefault(umo, {})
        if not isinstance(books, dict):
            books = {}
            data[umo] = books
        existed = str(comic.id) in books
        books[str(comic.id)] = {
            "title": comic.title,
            "ids": [str(chapter.id) for chapter in comic.chapters],
            "update_time": comic.update_time,
        }
        self._save(data)

        title = self.text.safe_text(
            comic.title or f"MW{comic.id}", self.settings.convert_title
        )
        if self.settings.subscribe_interval > 0:
            interval_text = (
                f"每 {self.settings.subscribe_interval} 秒检查一次"
                if self.settings.subscribe_interval < 3600
                else f"每 {self.settings.subscribe_interval // 3600} 小时检查一次"
            )
            hint = f"后台会{interval_text}，发现新话后推送到当前会话。"
        else:
            hint = "后台自动检查已关闭（subscribe_interval=0），当前只保存订阅，不会推送。"
        return (
            f"{'🔄 已更新订阅基线' if existed else '✅ 已订阅'}："
            f"《{title}》MW{comic.id}\n"
            f"当前 {len(comic.chapters)} 话。{hint}"
        )

    async def remove(self, umo: str, raw: str) -> str:
        _prefix, book_id = self.normalize_target(raw)
        if not book_id:
            return f"❌ 漫画ID必须是大于 0 的数字：{raw}"
        data = self._load()
        books = data.get(umo)
        if not isinstance(books, dict) or book_id not in books:
            return f"ℹ️ 当前会话没有订阅 MW{book_id}"
        books.pop(book_id, None)
        if books:
            data[umo] = books
        else:
            data.pop(umo, None)
        self._save(data)
        return f"✅ 已取消订阅 MW{book_id}"

    def list_text(self, umo: str) -> str:
        books = self._load().get(umo, {})
        if not isinstance(books, dict) or not books:
            return (
                "当前会话还没有订阅。\n"
                "用法：/mwsub <书号> 订阅更新（示例：/mwsub 5203）"
            )
        lines = [f"🔔 当前会话订阅（{len(books)}）："]
        for book_id, info in books.items():
            info = info if isinstance(info, dict) else {}
            title = self.text.safe_text(
                info.get("title", "") or "未知", self.settings.convert_title
            )
            count = len(info.get("ids") or [])
            lines.append(f"  MW{book_id} {title}（{count}话）")
        lines.append("")
        lines.append("💡 /mwsub <书号> 更新基线，/mwsub del <书号> 取消")
        return "\n".join(lines)

    def error_text(self, exc: Exception) -> str:
        """把订阅过程中的异常转成和 jm 同级的提示。"""
        return self.catalog.list_error(exc, "订阅")

    # ---------------- 后台检查 ----------------
    async def loop(self) -> None:
        while True:
            interval = max(0, int(self.settings.subscribe_interval or 0))
            if interval <= 0:
                return
            try:
                await asyncio.sleep(interval)
                await self.check_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(f"订阅检查出错：{exc}")
                await asyncio.sleep(60)

    async def check_once(self) -> None:
        data = self._load()
        if not data:
            return
        async with self.state.lock("subscription"):
            changed = False
            limit = max(
                1,
                min(
                    30,
                    int(getattr(self.settings, "subscription_push_limit", 10) or 10),
                ),
            )
            for umo, books in list(data.items()):
                if not isinstance(books, dict):
                    continue
                for book_id, info in list(books.items()):
                    if not isinstance(info, dict):
                        continue
                    try:
                        next_check_at = float(info.get("next_check_at", 0) or 0)
                    except (TypeError, ValueError):
                        next_check_at = 0.0
                    if time.time() < next_check_at:
                        continue
                    try:
                        comic = await self.catalog.detail(book_id)
                        if info.pop("fails", None) is not None:
                            changed = True
                        if info.pop("next_check_at", None) is not None:
                            changed = True

                        known = {str(item) for item in (info.get("ids") or [])}
                        new_chapters = [
                            chapter
                            for chapter in comic.chapters
                            if str(chapter.id) not in known
                        ]
                        if not new_chapters:
                            continue

                        title = self.text.safe_text(
                            comic.title or info.get("title", "") or f"MW{comic.id}",
                            self.settings.convert_title,
                        )
                        lines = [
                            f"🔔 订阅更新：《{title}》新增 {len(new_chapters)} 话"
                        ]
                        for chapter in new_chapters[:limit]:
                            chapter_name = self.text.safe_text(
                                chapter.title or "",
                                self.settings.convert_title,
                            )
                            lines.append(
                                f"  第{chapter.index}话 {chapter_name}".rstrip()
                            )
                        if len(new_chapters) > limit:
                            lines.append(f"  ... 共 {len(new_chapters)} 话")
                        lines.append("")
                        lines.append(f"/mwv {comic.id} 查看详情")
                        raw_text = "\n".join(lines)
                        if self.messaging is not None:
                            # 走消息层：图片模式下多行推送转图（图片保留原文），
                            # 文本回退时由 output_text() 补敏感词替换。
                            chain = self.messaging.build_chain(event=None, command="mwsub", text=raw_text)
                        else:
                            safe = self.text.safe_text(raw_text)
                            mask = getattr(self.text, "mask_sensitive", None)
                            if callable(mask):
                                safe = mask(safe)
                            chain = [Comp.Plain(safe)]

                        sent = await self.context.send_message(
                            umo,
                            MessageChain(chain=chain),
                        )
                        if sent is False:
                            logger.warning(f"订阅推送失败（会话不可用）：{umo}")
                            continue

                        info["ids"] = [str(chapter.id) for chapter in comic.chapters]
                        info["title"] = comic.title
                        info["update_time"] = comic.update_time
                        changed = True
                    except Exception as exc:
                        try:
                            fails = int(info.get("fails", 0) or 0) + 1
                        except (TypeError, ValueError):
                            fails = 1
                        info["fails"] = fails
                        interval = max(
                            60,
                            int(
                                getattr(self.settings, "subscribe_interval", 3600)
                                or 3600
                            ),
                        )
                        delay = min(
                            FAIL_BACKOFF_CAP_SECONDS,
                            interval * (2 ** min(fails, 4)),
                        )
                        info["next_check_at"] = time.time() + delay
                        changed = True
                        logger.warning(
                            f"检查订阅 MW{book_id} 失败（连续 {fails} 次，"
                            f"{delay} 秒后重试）：{exc}"
                        )
                    # 每本之间稍作间隔，避免集中请求触发限流
                    await asyncio.sleep(2)
            if changed:
                self._save(data)
