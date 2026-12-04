import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core.models import Chapter, Comic  # noqa: E402
from astrbot_plugin_manwa.handlers.download import DownloadHandler  # noqa: E402


class FakeEvent:
    @staticmethod
    def get_sender_id():
        return "1"


class FakeMessaging:
    plain = staticmethod(lambda event, text: text)


class FakeProgress:
    def update(self, *_args, **_kwargs):
        pass


class FakeCatalog:
    @staticmethod
    async def detail(_target):
        return Comic(
            id="1",
            title="并发测试",
            chapters=[
                Chapter(id=str(index), index=index, title=f"第{index}话")
                for index in range(1, 5)
            ],
        )


class FakeCache:
    @staticmethod
    def chapter_complete(*_args, **_kwargs):
        return False

    @staticmethod
    def chapter_image_paths(*_args, **_kwargs):
        return []

    @staticmethod
    def save_meta(_comic):
        pass


class FakeDownloader:
    def __init__(self):
        self.active = 0
        self.max_active = 0

    async def ensure_chapter(self, _comic, _chapter, max_page=None, on_progress=None):
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        if on_progress:
            on_progress(1, 1)
        await asyncio.sleep(0.03)
        self.active -= 1
        return [Path("001.jpg")], False, 1

    @staticmethod
    def filter_duplicate_units(units, _sent_ranges):
        return units, []


class DownloadPhotoThreadsTest(unittest.TestCase):
    def test_photo_threads_limits_chapter_concurrency(self):
        downloader = FakeDownloader()
        handler = DownloadHandler.__new__(DownloadHandler)
        handler.settings = SimpleNamespace(photo_threads=2, pdf_page_limit=100)
        handler.catalog = FakeCatalog()
        handler.cache = FakeCache()
        handler.downloader = downloader
        handler.progress = FakeProgress()
        handler.messaging = FakeMessaging()
        handler.client = None
        result = {"failed": 0, "files": 0}

        async def run():
            return [
                message
                async for message in handler._download_target(
                    FakeEvent(), "1", "[1/1] MW1", "pdf", "", 0, {}, result
                )
            ]

        with (
            patch(
                "astrbot_plugin_manwa.handlers.download.normalize_selected_ranges",
                side_effect=lambda comic, selected, cache: (selected, []),
            ),
            patch(
                "astrbot_plugin_manwa.handlers.download.expand_page_units",
                return_value=[],
            ),
        ):
            asyncio.run(run())

        self.assertEqual(downloader.max_active, 2)


if __name__ == "__main__":
    unittest.main()
