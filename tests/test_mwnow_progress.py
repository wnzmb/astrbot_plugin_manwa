import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.handlers.download import DownloadHandler  # noqa: E402


class NowProgressTest(unittest.TestCase):
    def test_identifying_target_has_clean_message(self):
        state = {
            "book_id": "",
            "title": "",
            "done": 0,
            "total": 0,
            "stage": "downloading",
        }
        self.assertEqual(
            DownloadHandler._progress_line(state),
            "正在识别漫画，请稍候",
        )

    def test_normal_progress_keeps_book_title(self):
        state = {
            "book_id": "123",
            "title": "测试漫画",
            "done": 2,
            "total": 5,
            "stage": "downloading",
        }
        self.assertEqual(
            DownloadHandler._progress_line(state),
            "MW123《测试漫画》：已完成 2/5 页，未完成 3 页",
        )


if __name__ == "__main__":
    unittest.main()
