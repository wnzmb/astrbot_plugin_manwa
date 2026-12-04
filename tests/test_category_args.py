import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.handlers.library import build_next_cmd, parse_category_args  # noqa: E402


class CategoryArgsTest(unittest.TestCase):
    def test_tag_and_page(self):
        tag, page, flags = parse_category_args(["韩漫", "2"])
        self.assertEqual((tag, page, flags), ("韩漫", 2, {}))

    def test_double_dash_flags(self):
        tag, page, flags = parse_category_args(["--area", "韩漫", "--sort", "收藏"])
        self.assertEqual(tag, "")
        self.assertEqual(flags, {"area": "韩漫", "sort": "收藏"})

    def test_single_dash_flags(self):
        # 聊天客户端会把 --area 渲染成 –area，用户手打 -area 也要能用
        tag, page, flags = parse_category_args(["韩漫", "-area", "韩漫", "-sort", "收藏"])
        self.assertEqual(tag, "韩漫")
        self.assertEqual(flags, {"area": "韩漫", "sort": "收藏"})

    def test_flag_without_value_kept_as_tag(self):
        tag, _, flags = parse_category_args(["-area"])
        self.assertEqual((tag, flags), ("-area", {}))

    def test_multiword_tag(self):
        tag, page, _ = parse_category_args(["爱情", "魔咒", "3"])
        self.assertEqual((tag, page), ("爱情 魔咒", 3))


class NextCmdTest(unittest.TestCase):
    def test_next_cmd_uses_single_dash(self):
        _, page, flags = parse_category_args(["韩漫", "-area", "韩漫"])
        cmd = build_next_cmd("韩漫", page, flags)
        self.assertEqual(cmd, "/mwcat 韩漫 2 -area 韩漫")
        self.assertNotIn("--", cmd)

    def test_next_cmd_without_flags(self):
        self.assertEqual(build_next_cmd("", 1, {}), "/mwcat 2")


if __name__ == "__main__":
    unittest.main()
