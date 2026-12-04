import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core import parsing  # noqa: E402

CARDS_HTML = """
<div class="manga-list">
  <a href="/book/5203" title="爱情魔咒 (完整版)"><img data-home-src="https://img/1.webp"></a>
  <a href="/book/5203" title="爱情魔咒 (完整版)"><img data-home-src="https://img/1.webp"></a>
  <a href="/book/47471" title="魔咒 (完整版)"><img src="https://mmwwccffiimmgg15.cc/static/images/logo.png"></a>
  <a href="/book/12345"><img data-original="https://img/3.webp"><p class="manga-list-2-title">无 title 属性</p></a>
</div>
"""

DETAIL_HTML = """
<h1 class="detail-main-info-title">爱情魔咒 (完整版)</h1>
<div class="detail-main-cover"><img data-original="https://img/cover.webp"></div>
<p class="detail-main-info-author">
  <span class="author-field">作者：</span><span class="detail-main-info-value">건한</span>
</p>
<p class="detail-main-info-author">
  <span class="author-field">状态：</span><span class="detail-main-info-value">已完结</span>
</p>
<p class="detail-main-info-author">
  <span class="author-field">地区：</span><span class="detail-main-info-value">韩国</span>
</p>
<p class="detail-desc">一接吻必会发生不幸吗……</p>
<span class="detail-list-title-3">2026-08-30更新</span>
<a href="/booklist/?tag=韩漫,15r,完整版">韩漫</a>
"""

CHAPTERS_HTML = """
<a href="/chapter/31530683" title="第11话 第11话：洗碗时被顶到最深处">…</a>
<a href="/chapter/31530684" title="第12话 第12话：灌精后三愿换所有权">…</a>
<a href="/chapter/31530683" title="重复链接">…</a>
"""

IMAGES_HTML = """
<img class="content-img" src="placeholder.webp" data-r-src="https://img/a.webp" data-sort="2">
<img class="content-img" src="placeholder.webp" data-r-src="https://img/b.webp" data-sort="1">
<img class="content-img" src="https://mmwwccffiimmgg15.cc/static/images/loading.webp" data-sort="3">
<img class="other" src="https://img/c.webp">
<img class="content-img" src="placeholder.webp" data-r-src="https://img/b.webp" data-sort="4">
"""


class ParsingTest(unittest.TestCase):
    def test_cards_dedupe_and_skip_static_cover(self):
        cards = parsing.parse_cards(CARDS_HTML)
        self.assertEqual([c["id"] for c in cards], ["5203", "47471", "12345"])
        self.assertEqual(cards[0]["title"], "爱情魔咒 (完整版)")
        self.assertEqual(cards[0]["cover"], "https://img/1.webp")
        # /static/images/ 是站点占位图，必须置空
        self.assertEqual(cards[1]["cover"], "")
        self.assertEqual(cards[2]["title"], "无 title 属性")

    def test_detail_fields(self):
        data = parsing.parse_detail(DETAIL_HTML)
        self.assertEqual(data["title"], "爱情魔咒 (完整版)")
        self.assertEqual(data["author"], "건한")
        self.assertEqual(data["status"], "已完结")
        self.assertEqual(data["region"], "韩国")
        self.assertEqual(data["update_time"], "2026-08-30")
        self.assertEqual(data["tags"], ["韩漫", "15r", "完整版"])

    def test_chapters_dedupe(self):
        chapters = parsing.parse_chapters(CHAPTERS_HTML)
        self.assertEqual([c["id"] for c in chapters], ["31530683", "31530684"])
        self.assertTrue(chapters[0]["title"].startswith("第11话"))

    def test_images_sorted_and_deduped(self):
        images = parsing.parse_images(IMAGES_HTML)
        self.assertEqual(images, ["https://img/b.webp", "https://img/a.webp"])

    def test_clean_strips_tags(self):
        self.assertEqual(parsing.clean("<p> 标题&nbsp;A </p>"), "标题 A")


if __name__ == "__main__":
    unittest.main()
