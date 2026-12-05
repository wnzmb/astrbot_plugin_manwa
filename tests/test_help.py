import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core.version import VERSION  # noqa: E402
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
        # 单横线不会被 Markdown 渲染成 –，并说明两级横线也认
        self.assertIn("-gender <受众>", text)
        self.assertIn("前缀一个或两个连字符都认", text)

    def test_category_option_values_listed(self):
        text = build_help(settings())
        for expected in (
            "受众：全部 / 一般向 / BL向 / 禁漫 / TL向 / GL向",
            "地区：全部 / 日漫 / 国漫 / 韩漫 / 台漫 / 其他 / 未分类",
            "状态：全部 / 连载中 / 完结",
            "排序：最新 / 最旧 / 收藏 / 新漫",
        ):
            self.assertIn(expected, text)

    def test_help_header_version_matches_metadata(self):
        text = build_help(settings())
        self.assertIn(f"帮助 v{VERSION}", text)
        metadata = (ROOT / "metadata.yaml").read_text(encoding="utf-8")
        self.assertIn(f"version: {VERSION}", metadata)

    def test_sections_and_alias(self):
        text = build_help(settings())
        for section in ("搜索", "详情", "下载", "订阅", "其他"):
            self.assertIn(section, text)
        self.assertIn("/mwd 与 /mwv 等价", text)
        self.assertIn("/mwdisk", text)
        self.assertIn("/mwclean [天数|all]", text)
        self.assertIn("/mwwhoami", text)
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

    def test_footer_reflects_cover_info_and_limits(self):
        text = build_help(
            settings(
                send_cover=False,
                include_info_page=False,
                daily_file_limit=5,
                hourly_file_limit=2,
            )
        )
        self.assertIn("📷 详情封面：不发送（配置已关闭）", text)
        self.assertIn("已关闭信息页/漫画信息.txt", text)
        self.assertIn("⏳ 文件限额：每日5 个、每小时2 个（0=不限）", text)

    def test_footer_defaults_cover_and_limits(self):
        text = build_help(settings())
        self.assertIn("📷 详情封面：发送（命令 -pic 可临时关闭）", text)
        self.assertIn("ZIP 根目录附漫画信息.txt", text)
        self.assertIn("⏳ 文件限额：每日不限、每小时不限（0=不限）", text)


if __name__ == "__main__":
    unittest.main()
