import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.handlers.system import build_help  # noqa: E402


def settings(**overrides):
    values = {
        "pdf_page_limit": 100,
        "zip_group_size": 5,
        "zip_page_limit": 200,
        "page_turn_timeout": 60,
        "page_turn_keyword_enabled": True,
        "max_batch_targets": 0,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class HelpTest(unittest.TestCase):
    def test_brackets_and_flags(self):
        text = build_help(settings())
        self.assertIn("/mws <关键词> [页码]", text)
        self.assertIn("/mwv <漫画ID>", text)
        self.assertIn("/mwhis [页码|clear]", text)
        # 单横线不会被 Markdown 渲染成 –，同时提示两级横线也可用
        self.assertIn("-gender <受众>", text)
        self.assertIn("--gender 这种两级横线也可以", text)

    def test_sections_and_alias(self):
        text = build_help(settings())
        for section in ("搜索", "详情", "下载", "订阅", "其他"):
            self.assertIn(section, text)
        self.assertIn("/mwd 与 /mwv 等价", text)
        self.assertIn("MW", text)

    def test_reflects_settings(self):
        text = build_help(settings(pdf_page_limit=50, zip_group_size=3, zip_page_limit=120))
        self.assertIn("每 50 页一册", text)
        self.assertIn("3 话/册，120 页上限", text)

    def test_page_turn_switch(self):
        self.assertIn("下一页/下页", build_help(settings()))
        self.assertIn("纯文本翻页已关闭", build_help(settings(page_turn_keyword_enabled=False)))

    def test_batch_limit_hint(self):
        self.assertIn("每批最多 3 个", build_help(settings(max_batch_targets=3)))


if __name__ == "__main__":
    unittest.main()
