"""BUG-011 / E2E-05 的回归用例。

BUG-011：`img2pdf` 的 `keywords` 必须传 list；传字符串会被 `",".join()`
按字符拆开（`韩,漫,,,`）。这里的用例要求环境里能 import img2pdf，
否则会走 Pillow 回退、没有 `/Keywords`，测不出问题（用 skipTest 明确标出）。

E2E-05：`/mwrank` 下一页命令要用帮助里写的展示名 `new`，不能泄漏站点
内部 data-type `newest`。
"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from PIL import Image  # noqa: E402

from astrbot_plugin_manwa.core.config import PluginSettings  # noqa: E402
from astrbot_plugin_manwa.core.models import Chapter, Comic  # noqa: E402
from astrbot_plugin_manwa.core.parsing import (  # noqa: E402
    display_rank_type,
    normalize_rank_type,
)
from astrbot_plugin_manwa.services.catalog import CatalogService  # noqa: E402
from astrbot_plugin_manwa.services.packaging import PackagingService  # noqa: E402
from astrbot_plugin_manwa.services.text import TextService  # noqa: E402


def has_img2pdf():
    try:
        import img2pdf  # noqa: F401
    except ImportError:
        return False
    return True


def read_pdf_keywords(pdf_path):
    try:
        from pypdf import PdfReader
    except ImportError:  # pragma: no cover - 环境缺 pypdf 时跳过
        from PyPDF2 import PdfReader
    reader = PdfReader(str(pdf_path))
    return (reader.metadata or {}).get("/Keywords")


class FakeUnit:
    """最小 PageUnit 替身：build_pdf 只用到 index。"""

    index = 1

    def __init__(self):
        self.chapter = Chapter(id="1", index=1)
        self.start = 1
        self.end = 1
        self.partial = False


class PdfKeywordsTest(unittest.TestCase):
    def setUp(self):
        if not has_img2pdf():
            self.skipTest("环境没有 img2pdf，build_pdf 会走 Pillow 回退，无法验证 /Keywords")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.tmp = Path(self.temp.name)
        plugin_dir = self.tmp / "data" / "plugins" / "astrbot_plugin_manwa"
        self.settings = PluginSettings.from_config({}, plugin_dir)
        self.settings.download_dir.mkdir(parents=True, exist_ok=True)
        self.settings.zip_dir.mkdir(parents=True, exist_ok=True)
        self.folder = self.tmp / "P1_第1话"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.image = self.folder / "001.webp"
        Image.new("RGB", (40, 60), (120, 40, 200)).save(self.image, "WEBP")
        self.packaging = PackagingService(self.settings, None)

    def build(self, keywords):
        output = self.settings.zip_dir / "MW1_P001.pdf"
        built = self.packaging.build_pdf(
            [(FakeUnit(), self.folder, [self.image])],
            output,
            Comic(id="1", title="测试", tags=list(keywords) if isinstance(keywords, list) else []),
            metadata={"title": "测试 P001", "author": "作者", "subject": "MW1", "keywords": keywords},
            cover_text=None,
        )
        self.assertEqual(built, output)
        return read_pdf_keywords(output)

    def test_list_keywords_are_joined_once(self):
        tags = ["韩漫", "15r", "19r", "完整版", "腹黑攻"]
        self.assertEqual(self.build(tags), "韩漫,15r,19r,完整版,腹黑攻")

    def test_legacy_string_keywords_are_split_back(self):
        """旧调用方传 `", ".join(tags)` 时也不能出现逐字符逗号。"""
        self.assertEqual(self.build("韩漫, 15r, 19r"), "韩漫,15r,19r")

    def test_single_keyword_has_no_stray_commas(self):
        self.assertEqual(self.build(["韩漫"]), "韩漫")

    def test_empty_keywords_omit_field(self):
        self.assertIsNone(self.build([]))


class RankDisplayTypeTest(unittest.TestCase):
    def test_newest_maps_to_new(self):
        self.assertEqual(display_rank_type("newest"), "new")

    def test_other_types_unchanged(self):
        self.assertEqual(display_rank_type("hot"), "hot")
        self.assertEqual(display_rank_type("end"), "end")

    def test_unknown_and_empty_pass_through(self):
        self.assertEqual(display_rank_type("whatever"), "whatever")
        self.assertEqual(display_rank_type(""), "")
        self.assertEqual(display_rank_type(None), "")

    def test_display_names_are_parseable(self):
        """展示名必须能被 normalize_rank_type 解析回去，命令才可执行。"""
        for site_type in ("newest", "hot", "end"):
            shown = display_rank_type(site_type)
            self.assertEqual(normalize_rank_type(shown), site_type)


class RankNextCommandTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        plugin_dir = Path(self.temp.name) / "data" / "plugins" / "astrbot_plugin_manwa"
        settings = PluginSettings.from_config({}, plugin_dir)
        settings.per_page = 2
        self.service = CatalogService(settings, None, TextService(settings), None)

    @staticmethod
    def section(site_type, count=5):
        return {
            "type": site_type,
            "name": "榜单",
            "items": [{"id": str(i), "title": f"标题{i}"} for i in range(1, count + 1)],
        }

    def test_newest_next_command_uses_new(self):
        text, total_pages, next_cmd = self.service.format_rank(self.section("newest"), 1)
        self.assertEqual(total_pages, 3)
        self.assertEqual(next_cmd, "/mwrank new 2")
        self.assertIn("下一页：/mwrank new 2", text)
        self.assertNotIn("newest", text)

    def test_hot_and_end_next_commands(self):
        for site_type in ("hot", "end"):
            _text, _total, next_cmd = self.service.format_rank(self.section(site_type), 1)
            self.assertEqual(next_cmd, f"/mwrank {site_type} 2")

    def test_last_page_has_no_next_command(self):
        _text, _total, next_cmd = self.service.format_rank(self.section("newest"), 3)
        self.assertEqual(next_cmd, "")


if __name__ == "__main__":
    unittest.main()
