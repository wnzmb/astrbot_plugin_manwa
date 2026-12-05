"""缓存维护与身份命令：/mwdisk、/mwclean、/mwwhoami。"""

from __future__ import annotations

import asyncio
import time

from astrbot.api.event import AstrMessageEvent


class MaintenanceHandler:
    CLEAN_CONFIRM_SECONDS = 30

    def __init__(self, settings, access, maintenance, state, messaging):
        self.settings = settings
        self.access = access
        self.maintenance = maintenance
        self.state = state
        self.messaging = messaging

    def _allowed(self, event) -> bool:
        return self.access.is_admin(event)

    def _active_book_ids(self) -> set[str]:
        """只跳过正在下载的漫画目录；历史目录不参与判断。"""
        active: set[str] = set()
        for info in getattr(self.state, "active_downloads", {}).values():
            if not isinstance(info, dict):
                continue
            book_id = str(info.get("book_id", "") or "")
            if book_id:
                active.add(book_id)
        return active

    @staticmethod
    def _clean_key(event, days):
        return (
            str(event.get_sender_id()),
            str(getattr(event, "unified_msg_origin", "") or ""),
            days,
        )

    async def disk(self, event: AstrMessageEvent):
        """查看下载缓存、ZIP 输出和数据目录占用。"""
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        if not self._allowed(event):
            yield self.messaging.plain(event, "⚠️ 只有管理员可以使用 /mwdisk")
            return

        yield self.messaging.plain(event, "💾 正在统计磁盘占用...")
        try:
            report, usage = await asyncio.to_thread(self.maintenance.disk_report)
        except Exception as exc:
            yield self.messaging.plain(event, f"❌ 统计失败：{type(exc).__name__}: {exc}")
            return

        lines = ["💾 缓存磁盘占用"]
        for item in report:
            if item["label"] == "下载缓存":
                lines.append(
                    f"\n📥 {item['label']}（{item['albums']} 个漫画目录）\n"
                    f"  图片：{item['images']} 个 / {self.maintenance.human_size(item['image_bytes'])}\n"
                    f"  metadata：{item['metadata']} 个 / {self.maintenance.human_size(item['metadata_bytes'])}\n"
                    f"  半成品：{item.get('temps', 0)} 个 / {self.maintenance.human_size(item.get('temp_bytes', 0))}\n"
                    f"  合计：{item['files']} 个文件 / {self.maintenance.human_size(item['bytes'])}"
                )
            else:
                lines.append(
                    f"\n🗂️ {item['label']}：{item['files']} 个 / "
                    f"{self.maintenance.human_size(item['bytes'])}"
                )
        lines.append(
            f"\n💽 磁盘剩余：{self.maintenance.human_size(usage.free)} / "
            f"{self.maintenance.human_size(usage.total)}"
        )
        lines.append("\n🧹 清理：/mwclean [天数|all]（保留 metadata.json）")
        yield self.messaging.plain(event, "\n".join(lines))

    async def clean(self, event: AstrMessageEvent):
        """清理缓存图片；必须显式给天数或 all，二次确认后删除。"""
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return
        if not self._allowed(event):
            yield self.messaging.plain(event, "⚠️ 只有管理员可以使用 /mwclean")
            return

        args = (event.message_str or "").split()
        if len(args) < 2:
            yield self.messaging.plain(event, self._clean_usage())
            return

        # 顺手淘汰已过期的待确认项，避免长期运行时字典只增不减。
        now = time.time()
        for key, expires_at in list(self.state.pending_cleans.items()):
            if not expires_at or expires_at <= now:
                self.state.pending_cleans.pop(key, None)

        token = str(args[1]).strip().lower()
        if token in ("all", "-all"):
            days = None
            days_label = "全部历史图片"
        elif token.isdigit() and int(token) > 0:
            days = int(token)
            days_label = f"{days} 天前"
        else:
            yield self.messaging.plain(event, self._clean_usage())
            return

        key = self._clean_key(event, days)
        pending = self.state.pending_cleans.get(key)
        if pending and pending > now:
            self.state.pending_cleans.pop(key, None)
            active = self._active_book_ids()
            try:
                result = await asyncio.to_thread(self.maintenance.clean, days, active)
            except Exception as exc:
                yield self.messaging.plain(
                    event, f"❌ 清理失败：{type(exc).__name__}: {exc}"
                )
                return
            text = (
                f"🧹 已清理 {days_label}的图片：{result['files']} 个 / "
                f"{self.maintenance.human_size(result['bytes'])}。\n"
                "metadata.json 已保留，话页数缓存仍可用。"
            )
            if result.get("failed"):
                text += f"\n⚠️ 有 {result['failed']} 个文件删除失败，详见日志。"
            if result.get("skipped_active"):
                text += f"\n⏭️ 跳过活动下载目录：{', '.join(result['skipped_active'])}"
            yield self.messaging.plain(event, text)
            return

        active = self._active_book_ids()
        try:
            preview = await asyncio.to_thread(
                self.maintenance.scan_clean, days, active
            )
        except Exception as exc:
            yield self.messaging.plain(
                event, f"❌ 统计失败：{type(exc).__name__}: {exc}"
            )
            return

        self.state.pending_cleans[key] = now + self.CLEAN_CONFIRM_SECONDS
        text = (
            f"🧹 准备清理 {days_label}的图片缓存\n"
            f"预计：{preview['files']} 个图片 / "
            f"{self.maintenance.human_size(preview['bytes'])}\n"
            "只会删除图片，metadata.json 会保留。"
        )
        if preview.get("skipped_active"):
            text += f"\n⏭️ 活动下载目录将跳过：{', '.join(preview['skipped_active'])}"
        if not preview["files"]:
            text += "\n\n当前没有符合条件的图片。"
        text += (
            f"\n\n{self.CLEAN_CONFIRM_SECONDS} 秒内再次发送相同命令确认清理。"
        )
        yield self.messaging.plain(event, text)

    @staticmethod
    def _clean_usage() -> str:
        return (
            "用法：/mwclean [天数|all]\n"
            "示例：/mwclean 7、/mwclean all。\n"
            "不填不会清理；只会删除图片，保留 metadata.json。"
        )

    async def whoami(self, event: AstrMessageEvent):
        """查看自己的发送者 ID 与 AstrBot 管理员身份。"""
        if not self.access.check_permission(event):
            yield self.messaging.plain(event, self.access.permission_denied_text(event))
            return

        sender_id = str(event.get_sender_id())
        is_admin = self.access.is_admin(event)
        yield self.messaging.plain(
            event,
            f"🆔 你的发送者ID：{sender_id}\n"
            f"👑 AstrBot管理员：{'是' if is_admin else '否'}",
        )
