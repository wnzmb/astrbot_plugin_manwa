import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.services.text import TextService  # noqa: E402


def settings(**overrides):
    values = {
        "sensitive_filter": True,
        "custom_sensitive_map": {"巨乳": "juru", "性虐待": "xingnvedai", "性虐": "xingnve"},
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class TextTest(unittest.TestCase):
    def test_replace_sensitive_word(self):
        service = TextService(settings())
        self.assertEqual(service.safe_text("巨乳人妻"), "juru人妻")

    def test_longer_word_wins(self):
        service = TextService(settings())
        # “性虐待”必须先于“性虐”被替换，否则会输出残缺拼音
        self.assertEqual(service.safe_text("性虐待"), "xingnvedai")

    def test_filter_off_passthrough(self):
        service = TextService(settings(sensitive_filter=False))
        self.assertEqual(service.safe_text("巨乳"), "巨乳")
        self.assertEqual(service.restore_tag("juru"), "juru")

    def test_restore_tag_from_config(self):
        service = TextService(settings())
        self.assertEqual(service.restore_tag("juru"), "巨乳")
        self.assertEqual(service.restore_tag("未知词"), "未知词")

    def test_restore_tag_ignores_unknown(self):
        service = TextService(settings(custom_sensitive_map={}))
        self.assertEqual(service.restore_tag("juru"), "juru")

    def test_empty_text(self):
        service = TextService(settings())
        self.assertEqual(service.safe_text(""), "")


if __name__ == "__main__":
    unittest.main()
