import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core.models import Chapter, Comic  # noqa: E402
from astrbot_plugin_manwa.services.catalog import CatalogService  # noqa: E402
from astrbot_plugin_manwa.services.text import TextService  # noqa: E402


def make_service(list_page_limit=0):
    settings = SimpleNamespace(
        convert_title=False,
        sensitive_filter=False,
        custom_sensitive_map={},
        per_page=2,
        list_page_limit=list_page_limit,
    )
    return CatalogService(settings, client=None, text=TextService(settings))


def make_comic():
    return Comic(
        id="5203",
        title="爱情魔咒 (完整版)",
        author="건한",
        status="已完结",
        region="韩国",
        kind="BL",
        tags=["韩漫", "完整版"],
        chapters=[
            Chapter(id="31530683", title="第11话 第11话：洗碗时被顶到最深处", index=11),
            Chapter(id="31530684", title="第12话 第12话：灌精后三愿换所有权", index=12),
        ],
    )


class CatalogFormatTest(unittest.TestCase):
    def test_list_uses_mw_id_prefix(self):
        text = make_service().format_list(
            "搜索：魔咒", [make_comic()], page=1, next_cmd="/mws 魔咒 2"
        )
        self.assertIn("1. [MW5203] 爱情魔咒 (完整版)", text)
        self.assertIn("/mwv <漫画ID>", text)
        self.assertNotIn("/book/", text)

    def test_detail_uses_mw_id(self):
        text = make_service().format_detail(make_comic())
        self.assertIn("🆔 MW5203", text)
        self.assertNotIn("/book/", text)

    def test_chapter_line_format(self):
        text, total_pages, next_cmd = make_service().chapter_page(make_comic(), 1)
        self.assertEqual(total_pages, 1)
        self.assertIn("第11话 [MW31530683] 第11话：洗碗时被顶到最深处", text)
        self.assertNotIn("/chapter/", text)
        self.assertEqual(next_cmd, "")

    def test_empty_search_hint(self):
        text = make_service().format_list("搜索：xxx", [], page=1, next_cmd="")
        self.assertIn("没有找到结果", text)

    def test_list_page_limit_truncates(self):
        comics = [make_comic(), Comic(id="47471", title="魔咒 (完整版)")]
        text = make_service(list_page_limit=1).format_list(
            "搜索：魔咒", comics, page=1, next_cmd="/mws 魔咒 2"
        )
        self.assertIn("本页 2 条", text)
        self.assertIn("只显示前 1 条", text)
        self.assertIn("1. [MW5203]", text)
        self.assertNotIn("[MW47471]", text)

    def test_list_page_limit_zero_shows_all(self):
        comics = [make_comic(), Comic(id="47471", title="魔咒 (完整版)")]
        text = make_service(list_page_limit=0).format_list(
            "搜索：魔咒", comics, page=1, next_cmd=""
        )
        self.assertIn("[MW47471]", text)
        self.assertNotIn("只显示前", text)


if __name__ == "__main__":
    unittest.main()
