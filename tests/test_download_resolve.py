import asyncio
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core.client import ManwaError  # noqa: E402
from astrbot_plugin_manwa.handlers.download import DownloadHandler  # noqa: E402
from astrbot_plugin_manwa.services.catalog import CatalogService  # noqa: E402


class FakeEvent:
    @staticmethod
    def get_sender_id():
        return "1"


class FakeMessaging:
    plain = staticmethod(lambda event, text: text)


class MissingDetailCatalog:
    @staticmethod
    async def detail(_target):
        raise ManwaError("未取到 /book/123 的详情")

    view_error = staticmethod(CatalogService.view_error)


class NetworkChapterClient:
    @staticmethod
    async def chapter_context(_target):
        raise ManwaError("源站不可达：全部域名失败")


class ChapterClient:
    @staticmethod
    async def chapter_context(_target):
        return {
            "book_id": "552481",
            "title": "测试漫画",
            "chapter_title": "第1话",
            "chapter_index": 1,
        }


class DownloadIdentityTest(unittest.TestCase):
    def test_target_label_uses_normalized_id(self):
        self.assertEqual(
            DownloadHandler.target_label(1, 2, "MW123"),
            "[1/2] MW123",
        )
        self.assertEqual(
            DownloadHandler.target_label(2, 2, "abc552481"),
            "[2/2] MW552481",
        )

    def test_dedupe_normalizes_id_but_keeps_different_expr(self):
        items = [
            {"target": "MW123", "expr": "", "latest": 0},
            {"target": "123", "expr": "", "latest": 0},
            {"target": "123", "expr": "1-2", "latest": 0},
        ]
        deduped = DownloadHandler.dedupe_items(items)
        self.assertEqual(
            [(item["target"], item["expr"]) for item in deduped],
            [("MW123", ""), ("123", "1-2")],
        )

    def test_resolve_failure_keeps_network_error(self):
        network = ManwaError("源站不可达：全部域名失败")
        error = DownloadHandler._resolve_failure(
            "123",
            ManwaError("未取到 /book/123 的详情"),
            network,
        )
        self.assertIs(error, network)

    def test_resolve_failure_maps_both_missing_to_not_found(self):
        error = DownloadHandler._resolve_failure(
            "123",
            ManwaError("未取到 /book/123 的详情"),
            ManwaError("章节 123 没有解析到图片"),
        )
        self.assertIn("未取到书号或章节 123", str(error))

    def test_resolve_propagates_network_when_both_paths_fail(self):
        handler = DownloadHandler.__new__(DownloadHandler)
        handler.catalog = MissingDetailCatalog()
        handler.client = NetworkChapterClient()

        with self.assertRaises(ManwaError) as ctx:
            asyncio.run(handler._resolve("123"))
        self.assertIn("源站不可达", str(ctx.exception))

    def test_download_target_reports_network_not_not_found(self):
        handler = DownloadHandler.__new__(DownloadHandler)
        handler.catalog = MissingDetailCatalog()
        handler.client = NetworkChapterClient()
        handler.messaging = FakeMessaging()
        result = {"failed": 0, "files": 0}

        async def run():
            return [
                message
                async for message in handler._download_target(
                    FakeEvent(), "123", "[1/1] MW123", "pdf", "", 0, {}, result
                )
            ]

        messages = asyncio.run(run())
        self.assertEqual(result["failed"], 1)
        self.assertIn("网络请求全部失败", messages[0])
        self.assertNotIn("找不到书号或章节", messages[0])

    def test_chapter_target_rejects_latest(self):
        handler = DownloadHandler.__new__(DownloadHandler)
        handler.catalog = MissingDetailCatalog()
        handler.client = ChapterClient()
        handler.messaging = FakeMessaging()
        result = {"failed": 0, "files": 0}

        async def run():
            return [
                message
                async for message in handler._download_target(
                    FakeEvent(), "p123", "[1/1] MW123", "pdf", "", 2, {}, result
                )
            ]

        messages = asyncio.run(run())
        self.assertEqual(result["failed"], 1)
        self.assertIn("仅支持漫画ID，不支持单章节ID", messages[0])


if __name__ == "__main__":
    unittest.main()
