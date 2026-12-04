import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.handlers.download import DownloadHandler  # noqa: E402


def parse(*args):
    return DownloadHandler.parse_args(["mw", *args])


class ParseArgsTest(unittest.TestCase):
    def test_comma_group_shares_expr(self):
        items = parse("5203,47471", "-c", "1-2")
        self.assertEqual(
            [(item["target"], item["expr"]) for item in items],
            [("5203", "1-2"), ("47471", "1-2")],
        )

    def test_per_target_expr(self):
        items = parse("5203", "-c", "1-2", "47471", "-c", "5:1-10")
        self.assertEqual(
            [(item["target"], item["expr"]) for item in items],
            [("5203", "1-2"), ("47471", "5:1-10")],
        )

    def test_target_without_expr_is_whole(self):
        items = parse("5203", "-c", "1", "47471")
        self.assertEqual(
            [(item["target"], item["expr"]) for item in items],
            [("5203", "1"), ("47471", "")],
        )

    def test_latest_per_target(self):
        items = parse("5203", "-latest", "2", "47471", "-latest", "3")
        self.assertEqual([item["latest"] for item in items], [2, 3])

    def test_conflict_on_same_target(self):
        with self.assertRaises(ValueError):
            parse("5203", "-c", "1", "-latest", "2")

    def test_conflict_across_default(self):
        with self.assertRaises(ValueError):
            parse("5203", "-c", "1", "-latest", "2", "47471")

    def test_unknown_option(self):
        with self.assertRaises(ValueError):
            parse("5203", "-x", "1")

    def test_missing_value(self):
        with self.assertRaises(ValueError):
            parse("5203", "-c")
        with self.assertRaises(ValueError):
            parse("5203", "-latest")

    def test_latest_must_be_positive(self):
        with self.assertRaises(ValueError):
            parse("5203", "-latest", "0")

    def test_chapter_target_pages_use_page_part(self):
        # 章节目标不看话序号前缀，只取冒号后的页段
        items = parse("31530507", "-c", "1:201-400")
        self.assertEqual(items[0]["expr"], "1:201-400")


if __name__ == "__main__":
    unittest.main()
