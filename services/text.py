"""文本处理：敏感词替换（词→拼音 + X乳/X交 内置规则）+ 简繁转换，依赖缺失时透传。

和 astrbot_plugin_jmcomic 保持同一套约定：
  配置每行 `敏感词=拼音`，输出时把敏感词换成拼音，降低 QQ 消息违规概率；
  配置表之外再跑两条内置规则（`.乳`、`.交`），覆盖配置里没列到的同族词
  （巨乳→juru、性交→xingjiao），与 jmcomic 的 sanitize_tags 保持一致，
  避免 `mws 巨乳` 这类关键词原样回显到 QQ 触发“消息内容违规”；
  `restore_tag` 负责把用户照着列表输入的拼音还原成站点可搜索的原词。
"""

from __future__ import annotations

import re


class TextService:
    # 内置规则：X乳 / X交 整词转拼音；pypinyin 缺失时跳过，退化成只用配置表
    _BUILTIN_PATTERNS = (re.compile(r".乳"), re.compile(r".交"))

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
        self._lazy_pinyin = None
        try:
            from pypinyin import lazy_pinyin  # type: ignore

            self._lazy_pinyin = lazy_pinyin
        except Exception:
            self._lazy_pinyin = None

    def _replace_builtin(self, match):
        word = match.group(0)
        pinyin = "".join(self._lazy_pinyin(word))
        self._alias.setdefault(pinyin, word)
        return pinyin

    def safe_text(self, text: str, convert: bool = False) -> str:
        if not text:
            return ""
        # 先统一成简体，再按简体词表屏蔽，和 jmcomic 的处理顺序一致
        if convert and self._zhconv is not None:
            try:
                text = self._zhconv.convert(text, "zh-hans")
            except Exception:
                pass
        if self.settings.sensitive_filter:
            for word, pinyin in self._pairs:
                if word in text:
                    text = text.replace(word, pinyin)
                    self._alias.setdefault(pinyin, word)
            if self._lazy_pinyin is not None:
                for pattern in self._BUILTIN_PATTERNS:
                    text = pattern.sub(self._replace_builtin, text)
        return text

    def restore_tag(self, keyword: str) -> str:
        """用户拿列表里显示的拼音去搜索时，还原成站点原词。"""
        keyword = (keyword or "").strip()
        if not keyword or not self.settings.sensitive_filter:
            return keyword
        reverse = {value: key for key, value in self._map.items() if value}
        # `.乳` 是运行时按拼音生成的，没有固定反查表，补一个最常见词兜底（同 jmcomic）
        reverse.setdefault("juru", "巨乳")
        reverse.update(self._alias)
        if keyword in reverse:
            return reverse[keyword]
        result = keyword
        for alias, original in sorted(
            reverse.items(), key=lambda item: len(item[0]), reverse=True
        ):
            if len(alias) >= 3 and alias in result:
                result = result.replace(alias, original)
        return result
