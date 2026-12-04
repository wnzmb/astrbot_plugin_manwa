"""订阅更新：按会话（umo）隔离，只推送新话，不自动下载。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from astrbot.api import logger
from astrbot.api.event import MessageChain
import astrbot.api.message_components as Comp


class SubscriptionService:
    def __init__(self, settings, client, catalog, state, context, text):
        self.settings = settings
        self.client = client
        self.catalog = catalog
        self.state = state
        self.context = context
        self.text = text
        self.path: Path = settings.data_dir / "subscriptions.json"

    # ---------------- 存储 ----------------
    def _load(self) -> dict:
        try:
            if self.path.exists():
                return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            pass
        return {}

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.path)

    # ---------------- 指令 ----------------
    async def add(self, umo: str, book_id: str) -> str:
        comic = await self.catalog.detail(book_id)
        data = self._load()
        books = data.setdefault(umo, {})
        books[comic.id] = {
            "title": comic.title,
            "ids": [chapter.id for chapter in comic.chapters],
            "update_time": comic.update_time,
        }
        self._save(data)
        return (
            f"🔔 已订阅《{self.text.safe_text(comic.title)}》\n"
            f"当前 {comic.chapter_count} 话，更新后会推送到本会话。"
        )

    async def remove(self, umo: str, book_id: str) -> str:
        data = self._load()
        books = data.get(umo, {})
        key = str(book_id).strip()
        if key not in books:
            return f"当前会话没有订阅 {key}"
        title = books.pop(key).get("title", key)
        self._save(data)
        return f"🔕 已取消订阅《{self.text.safe_text(title)}》"

    def list_text(self, umo: str) -> str:
        books = self._load().get(umo, {})
        if not books:
            return "当前会话还没有订阅。用法：/mwsub <书号>"
        lines = ["🔔 当前会话订阅："]
        for book_id, info in books.items():
            lines.append(
                f"· {self.text.safe_text(info.get('title', ''))}  /book/{book_id}"
                f"  （{len(info.get('ids', []))} 话，更新于 {info.get('update_time') or '未知'}）"
            )
        lines.append("")
        lines.append("取消：/mwsub del <书号>")
        return "\n".join(lines)

    # ---------------- 后台检查 ----------------
    async def loop(self) -> None:
        interval = max(60, self.settings.subscribe_interval)
        while True:
            try:
                await asyncio.sleep(interval)
                await self.check_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(f"订阅检查出错：{exc}")

    async def check_once(self) -> None:
        data = self._load()
        changed = False
        for umo, books in list(data.items()):
            for book_id, info in list(books.items()):
                try:
                    comic = await self.catalog.detail(book_id)
                except Exception as exc:
                    logger.debug(f"订阅检查 {book_id} 失败：{exc}")
                    continue
                known = set(info.get("ids", []))
                new_chapters = [
                    chapter for chapter in comic.chapters if chapter.id not in known
                ]
                if not new_chapters:
                    continue
                limit = self.settings.subscription_push_limit
                lines = [
                    f"🔔 《{self.text.safe_text(comic.title)}》更新了 {len(new_chapters)} 话",
                    "",
                ]
                for chapter in new_chapters[:limit]:
                    lines.append(
                        f"· P{chapter.index:03d} {self.text.safe_text(chapter.title)}"
                    )
                if len(new_chapters) > limit:
                    lines.append(f"…还有 {len(new_chapters) - limit} 话")
                lines.append("")
                lines.append(f"下载：/mw {comic.id} -latest {min(len(new_chapters), 10)}")
                try:
                    sent = await self.context.send_message(
                        umo,
                        MessageChain(
                            chain=[
                                Comp.Plain(
                                    self.text.safe_text("\n".join(lines))
                                )
                            ]
                        ),
                    )
                    if sent is False:
                        logger.warning(f"订阅推送失败（会话不可用）：{umo}")
                        continue
                except Exception as exc:
                    logger.warning(f"订阅推送异常 {umo}：{exc}")
                    continue
                info["ids"] = [chapter.id for chapter in comic.chapters]
                info["title"] = comic.title
                info["update_time"] = comic.update_time
                changed = True
        if changed:
            self._save(data)
