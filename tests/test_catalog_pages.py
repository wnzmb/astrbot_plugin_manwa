import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core.models import Chapter, Comic  # noqa: E402
from astrbot_plugin_manwa.core.parsing import (  # noqa: E402
    normalize_rank_type,
    parse_rank_sections,
)
from astrbot_plugin_manwa.services.cache import CacheService  # noqa: E402
from astrbot_plugin_manwa.services.catalog import CatalogService  # noqa: E402
from astrbot_plugin_manwa.services.text import TextService  # noqa: E402

RANK_HTML = """
<div class="rank-list-con">
<ul class="rank-list" id="rankList_1" data-type="newest" data-page="6">
  <a href="/book/101" title="新番一"><li><img data-original="/cover/101.webp"></li></a>
  <a href="/book/102" title="新番二"><li><img data-original="/cover/102.webp"></li></a>
</ul>
<ul class="rank-list" id="rankList_2" data-type="hot" data-page="6">
  <a href="/book/201" title="人气一"><li><img data-original="/cover/201.webp"></li></a>
  <a href="/book/202" title="人气二"><li><img data-original="/cover/202.webp"></li></a>
  <a href="/book/203" title="人气三"><li><img data-original="/cover/203.webp"></li></a>
</ul>
<ul class="rank-list" id="rankList_3" data-type="end" data-page="6">
  <a href="/book/301" title="完结一"><li><img data-original="/cover/301.webp"></li></a>
</ul>
</div>
"""


class FakeClient:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    async def chapter_page_count(self, chapter_id):
        self.calls.append(str(chapter_id))
        return self.pages.get(str(chapter_id), 0)


def make_settings(download_dir):
    return SimpleNamespace(
        convert_title=False,
        sensitive_filter=False,
        custom_sensitive_map={},
        per_page=2,
        list_page_limit=0,
        page_prefetch_pages=0,
        download_dir=Path(download_dir),
        zip_dir=Path(download_dir),
    )


def make_comic(total=12):
    return Comic(
        id="5203",
        title="爱情魔咒",
        author="건한",
        chapters=[
            Chapter(id=str(3000 + i), title=f"第{i}话 标题{i}", index=i) for i in range(1, total + 1)
        ],
    )


class ChapterPagesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = make_settings(self.tmp.name)
        self.cache = CacheService(self.settings)
        self.client = FakeClient({"3001": 27, "3002": 19})
        self.service = CatalogService(
            self.settings, self.client, TextService(self.settings), self.cache
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_enrich_fills_and_caches(self):
        comic = make_comic()
        asyncio.run(self.service.enrich_chapter_pages(comic, comic.chapters[:2]))
        self.assertEqual([chapter.pages for chapter in comic.chapters[:2]], [27, 19])
        self.assertEqual(sorted(self.client.calls), ["3001", "3002"])
        # 第二次全部命中 metadata，不再请求
        again = make_comic()
        asyncio.run(self.service.enrich_chapter_pages(again, again.chapters[:2]))
        self.assertEqual(len(self.client.calls), 2)
        self.assertEqual(again.chapters[0].pages, 27)

    def test_detail_prefills_cached_pages(self):
        comic = make_comic()
        self.cache.set_chapter_page_counts("5203", {"3001": (1, 27)})
        service = CatalogService(
            self.settings, self.client, TextService(self.settings), self.cache
        )
        service.apply_cached_pages(comic)
        self.assertEqual(comic.chapters[0].pages, 27)

    def test_chapter_line_shows_pages(self):
        comic = make_comic()
        comic.chapters[0].pages = 27
        line = self.service.format_chapter_line(comic.chapters[0], 1)
        self.assertIn("[MW3001]", line)
        self.assertIn("（27页）", line)
        self.assertNotIn("第1话 第1话", line)

    def test_detail_lists_first_ten(self):
        comic = make_comic(12)
        for chapter in comic.chapters[:10]:
            chapter.pages = 5
        text = self.service.format_detail(comic)
        self.assertIn("前 10 话", text)
        self.assertIn("第10话 [MW3010]", text)
        self.assertNotIn("[MW3011]", text)
        self.assertIn("共12话，仅显示前10话（查看全部：/mwlist 5203）", text)


class RankTest(unittest.TestCase):
    def test_parse_three_sections(self):
        sections = parse_rank_sections(RANK_HTML)
        self.assertEqual([section["type"] for section in sections], ["newest", "hot", "end"])
        self.assertEqual([item["id"] for item in sections[1]["items"]], ["201", "202", "203"])
        self.assertEqual(sections[1]["name"], "人气榜")

    def test_aliases(self):
        self.assertEqual(normalize_rank_type("新番"), "newest")
        self.assertEqual(normalize_rank_type("HOT"), "hot")
        self.assertEqual(normalize_rank_type("完结榜"), "end")
        self.assertEqual(normalize_rank_type("nope"), "")

    def test_format_rank_paginates(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = make_settings(tmp)
            service = CatalogService(settings, None, TextService(settings), None)
            section = parse_rank_sections(RANK_HTML)[1]
            text, total_pages, next_cmd = service.format_rank(section, 1)
            self.assertEqual(total_pages, 2)
            self.assertIn("第 1/2 页", text)
            self.assertIn("2. [MW202] 人气二", text)
            self.assertNotIn("[MW203]", text)
            self.assertEqual(next_cmd, "/mwrank hot 2")
            text2, _total, next2 = service.format_rank(section, 2)
            self.assertIn("3. [MW203] 人气三", text2)
            self.assertEqual(next2, "")


if __name__ == "__main__":
    unittest.main()
