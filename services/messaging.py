"""统一消息输出：唯一的 event.plain_result / chain_result 出口。

除了繁简转换与敏感词替换，这里还负责「可选输出转图」：
开关 output_image 打开后，只有多行内容才渲染成 PNG 内联发送；
错误、用法、状态、进度、下载回执一律保持文本，方便复制与排查。
渲染前文本已经过 output_text()（繁简 + 敏感词），图片里不会出现原文敏感词。
"""

from pathlib import Path

import astrbot.api.message_components as Comp

from .text_image import TextImageRenderer


# 内容型命令：开启图片模式后，多行结果才渲染为图片；短状态仍走文本
IMAGE_COMMANDS = {
    "mws",
    "mwt",
    "mwcat",
    "mwv",
    "mwlist",
    "mwrank",
    "mwhis",
    "mwrand",
    "mwsub",
}

# 这些前缀是错误/用法/状态/提示，一律文本，便于复制与排查
TEXT_PREFIXES = (
    "⚠️",
    "⚠",
    "❌",
    "ℹ️",
    "ℹ",
    "💡",
    "⏹️",
    "📊",
    "用法：",
    "当前",
)


class MessagingService:
    def __init__(self, settings, text, renderer=None):
        self.settings = settings
        self.text = text
        self.renderer = renderer or TextImageRenderer(settings)

    def command_name(self, event):
        """从 message_str 取命令名（去掉前缀 `/`）。"""
        try:
            first = (getattr(event, "message_str", "") or "").strip().split()[0]
            return first[1:] if first.startswith("/") else first
        except Exception:
            return ""

    def image_enabled(self):
        return bool(getattr(self.settings, "output_image", False))

    @staticmethod
    def _subcommand(event):
        try:
            parts = (getattr(event, "message_str", "") or "").split()
            return parts[1].lower() if len(parts) > 1 else ""
        except Exception:
            return ""

    def _force_image(self, event, command):
        """短写操作成功回执也转图（错误/用法仍文本）。

        manwa 只有 mwsub 属于这一类：`/mwsub <书号>` 订阅、`/mwsub del <书号>`
        取消都会改磁盘状态，回执里有书名/话数，适合转图；
        `/mwsub list` 走多行规则，`/mwsub` 无参与 `add` 走用法文本。
        其余写操作（`/mwclean`、`/mwhis clear`、`/mwdomain refresh`、`/mwstop`）
        不在 IMAGE_COMMANDS 里，始终文本：它们的回执含操作指引，图片里不好照做。
        """
        if not self.image_enabled() or command not in IMAGE_COMMANDS:
            return False
        if command != "mwsub":
            return False
        sub = self._subcommand(event)
        if not sub or sub in {"add", "list", "ls", "列表"}:
            return False
        return True

    @staticmethod
    def _looks_like_prompt(text):
        """错误/用法/确认/状态类提示一律文本，便于复制与排查。"""
        stripped = str(text or "").lstrip()
        if not stripped:
            return False
        if stripped.startswith(TEXT_PREFIXES):
            return True
        return "用法：" in stripped[:120]

    def should_render_image(self, command, text):
        if not self.image_enabled() or not text:
            return False
        if str(command or "") not in IMAGE_COMMANDS:
            return False
        # 只按「多行」判定：单行进度/状态（哪怕关键词很长）始终走文本
        return "\n" in str(text)

    def output_text(self, event, text):
        return self.text.safe_text(text, self.settings.convert_title)

    def _image_components(self, event, text):
        """把文本渲染成图片组件；失败返回 None。

        先过 output_text()（繁简 + 敏感词），保证图片里不出现原文敏感词。
        """
        try:
            display = self.output_text(event, text)
            images = self.renderer.render(display)
        except Exception:
            return None
        if not images:
            return None
        return [Comp.Image.fromBytes(png) for png in images]

    def build_chain(self, event, command, text, force_text=False):
        """给直发路径用：返回 MessageChain 的组件列表（Plain 或 Image）。"""
        text = "" if text is None else str(text)
        if (
            not force_text
            and not self._looks_like_prompt(text)
            and (
                self._force_image(event, command)
                or self.should_render_image(command, text)
            )
        ):
            components = self._image_components(event, text)
            if components:
                return components
        return [Comp.Plain(self.output_text(event, text))]

    def plain(self, event, text):
        command = self.command_name(event)
        if (
            not self._looks_like_prompt(text)
            and (
                self._force_image(event, command)
                or self.should_render_image(command, text)
            )
        ):
            components = self._image_components(event, text)
            if components:
                return event.chain_result(components)
        return event.plain_result(self.output_text(event, text))

    def chain(self, event, components):
        safe = []
        for component in components:
            if isinstance(component, Comp.Plain):
                safe.append(
                    Comp.Plain(
                        self.output_text(event, getattr(component, "text", ""))
                    )
                )
            else:
                safe.append(component)
        return event.chain_result(safe)

    # ========== QQ 消息违规检测 ==========
    def backend_log_path(self):
        """定位 AstrBot 的 backend.log，用于检测平台静默拦截。"""
        candidates = []
        try:
            # .../.astrbot/data/plugin_data/<plugin> -> .../.astrbot/logs/backend.log
            candidates.append(self.settings.data_dir.parents[2] / "logs" / "backend.log")
            candidates.append(self.settings.data_dir.parents[1] / "logs" / "backend.log")
        except Exception:
            pass
        candidates.append(Path("logs") / "backend.log")
        for path in candidates:
            try:
                if path.exists():
                    return path
            except Exception:
                continue
        return None

    def log_pos(self):
        path = self.backend_log_path()
        if path is None:
            return 0
        try:
            return path.stat().st_size
        except Exception:
            return 0

    def log_has_violation(self, offset):
        """从 offset 开始读日志，检测“消息内容违规”类错误。"""
        path = self.backend_log_path()
        if path is None:
            return False
        try:
            size = path.stat().st_size
            if offset <= 0 or offset > size:
                offset = max(0, size - 65536)
            with path.open("r", encoding="utf-8", errors="ignore") as f:
                f.seek(offset)
                text = f.read()
        except Exception:
            return False
        return any(k in text for k in ("消息内容违规", "内容违规", "40034006"))

    @staticmethod
    def is_violation_error(err):
        """递归检查发送异常及重试原因里是否包含违规关键词。"""
        texts = []
        cur = err
        for _ in range(6):
            if cur is None:
                break
            try:
                texts.append(str(cur))
            except Exception:
                pass
            last_attempt = getattr(cur, "last_attempt", None)
            if last_attempt is not None:
                try:
                    texts.append(str(last_attempt.exception()))
                except Exception:
                    pass
            cur = getattr(cur, "__cause__", None) or getattr(cur, "__context__", None)
        text = " ".join(texts)
        return any(k in text for k in ("消息内容违规", "内容违规", "40034006"))

    def file(self, event, path, note=""):
        components = []
        if note:
            components.append(Comp.Plain(note))
        components.append(Comp.File(file=str(path), name=path.name))
        return self.chain(event, components)

    @staticmethod
    def is_qq_official(event) -> bool:
        try:
            return event.get_platform_name() == "qq_official"
        except Exception:
            return False

    def message_budget(self, event):
        """QQ 官方单聊 4 条、群聊 5 条；其他平台不限制。"""
        if not self.is_qq_official(event):
            return None
        try:
            return 5 if str(event.get_group_id() or "") else 4
        except Exception:
            return 4
