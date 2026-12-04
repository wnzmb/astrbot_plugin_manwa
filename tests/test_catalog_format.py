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
        self.assertIn("🆔 ID:    MW5203", text)
        self.assertNotIn("/book/", text)

    def test_detail_can_hide_author_and_tags(self):
        text = make_service().format_detail(
            make_comic(), show_author=False, show_tags=False
        )
        self.assertNotIn("✍️ 作者:", text)
        self.assertNotIn("🏷️ 标签:", text)
        self.assertIn("📅 最后更新:", text)

    def test_detail_footer_has_three_download_hints(self):
        text = make_service().format_detail(make_comic())
        self.assertIn("💡 /mwlist 5203 话列表", text)
        self.assertIn("/mw 5203 PDF", text)
        self.assertIn("/mwzip 5203 ZIP", text)
        self.assertNotIn("页数按需抓取", text)

    def test_detail_shows_all_tags_description_and_update_time(self):
        comic = make_comic()
        comic.tags = [f"标签{i}" for i in range(1, 21)]
        comic.description = "长简介" * 200
        comic.update_time = "2026-12-04"
        text = make_service().format_detail(comic)
        self.assertIn("标签20", text)
        self.assertIn(comic.description, text)
        self.assertIn("📅 最后更新:  2026-12-04", text)

    def test_detail_partial_pages_are_not_called_total(self):
        comic = make_comic()
        comic.chapters[0].index = 1
        comic.chapters[1].index = 2
        comic.chapters[0].pages = 7
        text = make_service().format_detail(comic)
        self.assertIn("📄 已抓取:    前 1 话共 7 页", text)
        self.assertNotIn("总页数", text)

    def test_detail_full_pages_show_total(self):
        comic = make_comic()
        comic.chapters[0].pages = 7
        comic.chapters[1].pages = 8
        text = make_service().format_detail(comic)
        self.assertIn("📄 总页数:    15 页", text)
        self.assertNotIn("已抓取", text)

    def test_detail_empty_author_and_tags_show_none(self):
        comic = make_comic()
        comic.author = ""
        comic.tags = []
        text = make_service().format_detail(comic)
        self.assertIn("✍️ 作者:  无", text)
        self.assertIn("🏷️ 标签:  无", text)

    def test_detail_empty_chapters_show_placeholder(self):
        comic = make_comic()
        comic.chapters = []
        text = make_service().format_detail(comic)
        self.assertIn("共0话", text)
        self.assertIn("暂无话", text)
        self.assertIn("总页数:    未知", text)

    def test_view_error_maps_missing_and_network(self):
        from astrbot_plugin_manwa.core.client import ManwaError

        self.assertEqual(
            make_service().view_error(ManwaError("未取到 /book/1 的详情")),
            "❌ 查无此本/话，请检查 ID 是否正确",
        )
        self.assertIn("网络请求全部失败", make_service().view_error(ManwaError("源站不可达：x")))

        text, total_pages, next_cmd = make_service().chapter_page(make_comic(), 1)
        self.assertEqual(total_pages, 1)
        self.assertIn("第11话 [MW31530683] 洗碗时被顶到最深处", text)
        self.assertNotIn("/chapter/", text)
        self.assertEqual(next_cmd, "")

    def test_chapter_page_matches_jmlist_layout(self):
        text, total_pages, next_cmd = make_service().chapter_page(make_comic(), 1)
        self.assertIn("📚 爱情魔咒 (完整版)", text)
        self.assertIn("🆔 MW5203 | 共2话 | 第1/1页", text)
        self.assertIn("━━━━━━━━━━━━━━━", text)
        self.assertIn("前方编号为网站话序号", text)
        self.assertIn("💡 下载单话：/mw <章节id>；下载全本：/mw 5203", text)
        self.assertNotIn("页数按需抓取", text)
        self.assertEqual(total_pages, 1)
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
