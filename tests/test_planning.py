import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core.models import Chapter, Comic, PageUnit  # noqa: E402
from astrbot_plugin_manwa.services.packaging import PackagingService  # noqa: E402
from astrbot_plugin_manwa.services.quota import QuotaService  # noqa: E402
from astrbot_plugin_manwa.services.selection import (  # noqa: E402
    merge_page_ranges,
    pack_units,
    resume_expr,
    select_chapters,
)
from astrbot_plugin_manwa.services.cache import CacheService  # noqa: E402


def make_comic(total: int = 10) -> Comic:
    return Comic(
        id="5203",
        title="爱情魔咒",
        author="건한",
        tags=["韩漫", "BL"],
        chapters=[Chapter(id=str(1000 + i), title=f"第{i}话", index=i) for i in range(1, total + 1)],
    )


class FakeCache:
    """按话返回固定的页数，不碰磁盘。"""

    def __init__(self, pages):
        self.pages = pages

    def chapter_dir(self, book_id, chapter_id, index):
        return Path(f"/fake/{book_id}/{chapter_id}")

    def images(self, folder):
        count = self.pages.get(int(Path(str(folder)).name) - 1000, 0)
        return [Path(f"{i:03d}.jpg") for i in range(1, count + 1)]

    def chapter_page_count(self, book_id, chapter_id):
        return self.pages.get(int(chapter_id) - 1000, 0)


class SelectionPlanTest(unittest.TestCase):
    def test_merge_ranges(self):
        self.assertEqual(
            merge_page_ranges([(10, 20), (1, 5), (6, 9), (30, 40), (35, None)]),
            [(1, 20), (30, None)],
        )

    def test_page_ranges_are_merged_per_chapter(self):
        selected, _invalid, _notes = select_chapters(make_comic(), "5:1-3,5:4-8,5:20-25")
        ranges = [item[2] for item in selected]
        self.assertEqual(ranges, [(1, 8), (20, 25)])

    def test_pack_units_limits(self):
        comic = make_comic()
        units = [
            PageUnit(1, comic.chapters[0], 1, 60, 60),
            PageUnit(2, comic.chapters[1], 1, 60, 60),
            PageUnit(3, comic.chapters[2], 1, 30, 30),
        ]
        groups = pack_units(units, max_pages=100, max_units=2)
        # 60+60 超过 100 页，第二话起新册；第三话 30 页可以并入第二册
        self.assertEqual([[unit.index for unit in group] for group in groups], [[1], [2, 3]])
        page_groups = pack_units(units, max_pages=100)
        self.assertEqual([[unit.index for unit in group] for group in page_groups], [[1], [2, 3]])
        unit_groups = pack_units(units, max_units=2)
        self.assertEqual([[unit.index for unit in group] for group in unit_groups], [[1, 2], [3]])

    def test_partial_flag_and_suffix(self):
        comic = make_comic()
        cache = FakeCache({1: 250})
        from astrbot_plugin_manwa.services.selection import plan_pdf_groups

        groups = plan_pdf_groups(comic, [(1, comic.chapters[0], None)], cache, 100)
        units = [unit for group in groups for unit in group]
        self.assertEqual([(u.start, u.end) for u in units], [(1, 100), (101, 200), (201, 250)])
        self.assertTrue(all(unit.partial for unit in units))

        packaging = PackagingService(SimpleNamespace(zip_dir=Path("."), jpeg_quality=88), cache)
        entries = [(units[0], Path("."), [Path("a.jpg")])]
        self.assertEqual(packaging.file_stem_for_entries(comic, entries), "MW5203_P001_p001-100")

    def test_whole_chapter_stem_and_group_stem(self):
        comic = make_comic()
        cache = FakeCache({1: 30, 2: 40, 3: 20})
        packaging = PackagingService(SimpleNamespace(zip_dir=Path("."), jpeg_quality=88), cache)
        unit1 = PageUnit(1, comic.chapters[0], 1, 30, 30)
        unit2 = PageUnit(2, comic.chapters[1], 1, 40, 40)
        unit3 = PageUnit(3, comic.chapters[2], 1, 20, 20)

        single = packaging.file_stem_for_entries(comic, [(unit1, Path("."), [])])
        self.assertEqual(single, "MW5203_P001")

        grouped = packaging.file_stem_for_entries(
            comic, [(unit1, Path("."), []), (unit2, Path("."), [])]
        )
        self.assertEqual(grouped, "MW5203_P001-P002")

        sparse = packaging.file_stem_for_entries(
            comic, [(unit1, Path("."), []), (unit3, Path("."), [])]
        )
        self.assertEqual(sparse, "MW5203_P001,P003")

    def test_zip_arc_dir(self):
        chapter = Chapter(id="31530683", title="第11话", index=11)
        whole = PageUnit(11, chapter, 1, 75, 75)
        part = PageUnit(11, chapter, 1, 30, 75)
        self.assertEqual(PackagingService.zip_arc_dir(whole), "P31530683_第11话")
        self.assertEqual(PackagingService.zip_arc_dir(part), "P31530683_第11话_p001-030")

    def test_resume_expr(self):
        comic = make_comic()
        whole = PageUnit(3, comic.chapters[2], 1, 60, 60)
        part = PageUnit(5, comic.chapters[4], 201, 240, 400)
        self.assertEqual(resume_expr([[whole, part]]), "3,5:201-240")


class QuotaTest(unittest.TestCase):
    def make(self, daily=2, hourly=0):
        temp = tempfile.mkdtemp(prefix="manwa-quota-")
        settings = SimpleNamespace(data_dir=Path(temp), daily_file_limit=daily, hourly_file_limit=hourly)
        return QuotaService(settings)

    def test_block_and_status(self):
        quota = self.make(daily=2)
        quota.record_file_send()
        self.assertIn("今日文件 1/2", quota.status_text())
        self.assertEqual(quota.block_text(3), "")
        quota.record_file_send()
        self.assertTrue(QuotaService.quota_reached(quota.file_quota()))
        text = quota.block_text(3)
        self.assertIn("剩余 3 个文件未发送", text)
        self.assertIn("不会重新下载", text)

    def test_unlimited(self):
        quota = self.make(daily=0, hourly=0)
        quota.record_file_send(5)
        self.assertFalse(QuotaService.quota_reached(quota.file_quota()))
        self.assertEqual(quota.status_text(), "今日文件 5/不限，最近1小时 5/不限")


class CacheCompleteTest(unittest.TestCase):
    def test_expected_page_count(self):
        temp = Path(tempfile.mkdtemp(prefix="manwa-cache-"))
        settings = SimpleNamespace(download_dir=temp)
        cache = CacheService(settings)
        comic = make_comic(2)
        cache.save_meta(comic)
        chapter = comic.chapters[0]

        folder = cache.chapter_dir(comic.id, chapter.id, chapter.index)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "001.webp").write_bytes(b"x" * 100)
        # 页数未知时只要缓存非空就算完整（和 jmcomic 一致）
        self.assertTrue(cache.chapter_complete(comic.id, chapter.id, chapter.index))

        cache.set_chapter_page_count(comic.id, chapter.id, chapter.index, 2)
        self.assertFalse(cache.chapter_complete(comic.id, chapter.id, chapter.index))
        (folder / "002.webp").write_bytes(b"x" * 100)
        self.assertTrue(cache.chapter_complete(comic.id, chapter.id, chapter.index))
        self.assertTrue(cache.chapter_complete(comic.id, chapter.id, chapter.index, max_page=2))

        cache.set_chapter_page_count(comic.id, chapter.id, chapter.index, 5)
        self.assertFalse(cache.chapter_complete(comic.id, chapter.id, chapter.index))
        self.assertFalse(cache.chapter_complete(comic.id, chapter.id, chapter.index, max_page=3))
        self.assertTrue(cache.chapter_complete(comic.id, chapter.id, chapter.index, max_page=2))

        # save_meta 重写时不能把 chapter_pages 丢掉
        cache.save_meta(comic)
        self.assertEqual(cache.chapter_page_count(comic.id, chapter.id), 5)


if __name__ == "__main__":
    unittest.main()
