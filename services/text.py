"""文本处理：敏感词替换（词→拼音）+ 简繁转换，依赖缺失时透传。

和 astrbot_plugin_jmcomic 保持同一套约定：
  配置每行 `敏感词=拼音`，输出时把敏感词换成拼音，降低 QQ 消息违规概率；
  `restore_tag` 负责把用户照着列表输入的拼音还原成站点可搜索的原词。
"""

from __future__ import annotations


class TextService:
    def __init__(self, settings):
        self.settings = settings
        self._map = dict(getattr(settings, "custom_sensitive_map", {}) or {})
        # 长词优先，避免“性虐待”被“性虐”截断
        self._pairs = sorted(self._map.items(), key=lambda item: len(item[0]), reverse=True)
        self._alias: dict[str, str] = {}
        self._zhconv = None
        try:
            import zhconv  # type: ignore

            self._zhconv = zhconv
        except Exception:
            self._zhconv = None

    def safe_text(self, text: str, convert: bool = False) -> str:
        if not text:
            return ""
        if self.settings.sensitive_filter:
            for word, pinyin in self._pairs:
                if word in text:
                    text = text.replace(word, pinyin)
                    self._alias.setdefault(pinyin, word)
        if convert and self._zhconv is not None:
            try:
                text = self._zhconv.convert(text, "zh-hans")
            except Exception:
                pass
        return text

    def restore_tag(self, keyword: str) -> str:
        """用户拿列表里显示的拼音去搜索时，还原成站点原词。"""
        keyword = (keyword or "").strip()
        if not keyword or not self.settings.sensitive_filter:
            return keyword
        reverse = {value: key for key, value in self._map.items() if value}
        reverse.update(self._alias)
        return reverse.get(keyword, keyword)
