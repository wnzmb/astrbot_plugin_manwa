"""文本处理：敏感词替换 + 简繁转换（都可缺依赖，缺了就透传）。"""

from __future__ import annotations


class TextService:
    def __init__(self, settings):
        self.settings = settings
        self._sensitive = self._parse_sensitive(settings.custom_sensitive)
        self._zhconv = None
        try:
            import zhconv  # type: ignore

            self._zhconv = zhconv
        except Exception:
            self._zhconv = None

    @staticmethod
    def _parse_sensitive(raw: str) -> list[tuple[str, str]]:
        pairs: list[tuple[str, str]] = []
        for line in (raw or "").splitlines():
            line = line.strip()
            if not line or "=" not in line:
                continue
            source, target = line.split("=", 1)
            source = source.strip()
            target = target.strip()
            if source and target:
                pairs.append((source, target))
        # 长词优先，避免短词先命中把长词拆碎
        pairs.sort(key=lambda item: len(item[0]), reverse=True)
        return pairs

    def restore_tag(self, keyword: str) -> str:
        return keyword or ""

    def safe_text(self, text: str, convert: bool = False) -> str:
        if not text:
            return ""
        for source, target in self._sensitive:
            text = text.replace(source, target)
        if convert and self._zhconv is not None:
            try:
                text = self._zhconv.convert(text, "zh-hans")
            except Exception:
                pass
        return text
