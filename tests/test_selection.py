import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core.models import Chapter, Comic  # noqa: E402
from astrbot_plugin_manwa.services.download import (  # noqa: E402
    SelectionError,
    parse_chapter_expr,
)
from astrbot_plugin_manwa.services.selection import select_chapters  # noqa: E402


def make_comic(total: int = 10) -> Comic:
    return Comic(
        id="5203",
        title="爱情魔咒",
        chapters=[Chapter(id=str(1000 + i), title=f"第{i}话", index=i) for i in range(1, total + 1)],
    )


class SelectionTest(unittest.TestCase):
    def test_single_chapter(self):
        chapters, slices = parse_chapter_expr("3", make_comic())
        self.assertEqual([c.index for c in chapters], [3])
        self.assertEqual(slices, {})

    def test_range_and_list(self):
        chapters, _ = parse_chapter_expr("1-5", make_comic())
        self.assertEqual([c.index for c in chapters], [1, 2, 3, 4, 5])
        chapters, _ = parse_chapter_expr("1,3,5", make_comic())
        self.assertEqual([c.index for c in chapters], [1, 3, 5])

    def test_reversed_range_is_sorted(self):
        chapters, _ = parse_chapter_expr("5-2", make_comic())
        self.assertEqual([c.index for c in chapters], [2, 3, 4, 5])

    def test_page_slice_open_end(self):
        chapters, slices = parse_chapter_expr("5:201-", make_comic())
        self.assertEqual([c.index for c in chapters], [5])
        self.assertEqual((slices[5][0].start, slices[5][0].end), (201, None))

    def test_page_slice_closed(self):
        _, slices = parse_chapter_expr("5:201-400", make_comic())
        self.assertEqual((slices[5][0].start, slices[5][0].end), (201, 400))

    def test_multiple_slices_in_one_chapter(self):
        _, slices = parse_chapter_expr("5:1-3,5:10-12", make_comic())
        self.assertEqual(len(slices[5]), 2)

    def test_out_of_range_rejected(self):
        # 完全不存在的单话：没有可选项，旧接口仍然抛错
        with self.assertRaises(SelectionError):
            parse_chapter_expr("11", make_comic())

    def test_partial_over_range_is_tolerated(self):
        # 8-20 里只有 8/9/10 存在：按 jmcomic 的宽容口径保留有效项，其余进 invalid
        selected, invalid, _notes = select_chapters(make_comic(), "8-20")
        self.assertEqual([item[0] for item in selected], [8, 9, 10])
        self.assertEqual(invalid, [str(i) for i in range(11, 21)])

    def test_garbage_rejected(self):
        with self.assertRaises(SelectionError):
            parse_chapter_expr("abc", make_comic())
        with self.assertRaises(SelectionError):
            parse_chapter_expr(" ", make_comic())


if __name__ == "__main__":
    unittest.main()
