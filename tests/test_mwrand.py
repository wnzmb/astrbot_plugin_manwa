import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core.models import Chapter, Comic  # noqa: E402
from astrbot_plugin_manwa.handlers.search import SearchHandler  # noqa: E402


class FakeAccess:
    @staticmethod
    def check_permission(_event):
        return True

    @staticmethod
    def permission_denied_text(_event):
        return "denied"


class FakeText:
    @staticmethod
    def safe_text(text, *_args):
        return text

    @staticmethod
    def restore_tag(_text):
        return "RESTORED"


class FakeMessaging:
    text = FakeText()
    plain = staticmethod(lambda event, text: text)


class FakePagination:
    @staticmethod
    def clear(_event):
        pass


class FakeCatalog:
    def __init__(self, search_results=None, sections=None, detail=None, detail_error=None):
        self.search_results = search_results or []
        self.sections = sections or []
        self.detail_result = detail
        self.detail_error = detail_error
        self.search_calls = []
        self.detail_calls = []

    async def search_page(self, keyword, page=1):
        self.search_calls.append((keyword, page))
        return list(self.search_results), False

    async def rank_sections(self):
        return list(self.sections)

    @staticmethod
    def pick_random(items):
        return items[0] if items else None

    async def detail(self, book_id):
        self.detail_calls.append(book_id)
        if self.detail_error is not None:
            raise self.detail_error
        return self.detail_result or make_comic()

    @staticmethod
    def detail_page_info(_comic):
        return "总页数", "30 页"

    @staticmethod
    def friendly_error(exc, action):
        return f"⚠️ {action}失败：{exc}"


def make_comic():
    return Comic(
        id="123",
        title="测试漫画",
        tags=["标签1", "标签2"],
        chapters=[
            Chapter(id="1", title="第1话", index=1),
            Chapter(id="2", title="第2话", index=2),
        ],
    )


class FakeEvent:
    def __init__(self, message):
        self.message_str = message


def make_handler(catalog):
    return SearchHandler(
        SimpleNamespace(convert_title=True, convert_tags=True),
        FakeAccess(),
        catalog,
        FakeMessaging(),
        FakePagination(),
    )


def run(handler, message):
    event = FakeEvent(message)

    async def collect():
        return [item async for item in handler.random(event)]

    return asyncio.run(collect())


class RandomTest(unittest.TestCase):
    def test_tag_uses_search_page_and_compact_output(self):
        catalog = FakeCatalog(search_results=[make_comic()])
        handler = make_handler(catalog)

        messages = run(handler, "/mwrand juru")

        self.assertEqual(catalog.search_calls, [("juru", 1)])
        self.assertIn("正在从「juru」标签", messages[0])
        self.assertIn("📖 测试漫画", messages[1])
        self.assertIn("🆔 MW123", messages[1])
        self.assertIn("🏷️ 标签1, 标签2", messages[1])
        self.assertIn("📄 2话 / 30 页", messages[1])
        self.assertIn("发 /mw 123 下载", messages[1])
        self.assertNotIn("━━", messages[1])

    def test_no_tag_merges_rank_sections(self):
        catalog = FakeCatalog(
            sections=[
                {"items": [{"id": "1", "title": "榜单一"}]},
                {"items": [{"id": "2", "title": "榜单二"}]},
            ]
        )
        handler = make_handler(catalog)

        messages = run(handler, "/mwrand")

        self.assertIn("排行榜", messages[0])
        self.assertEqual(catalog.detail_calls, ["1"])
        self.assertIn("🆔 MW123", messages[1])

    def test_tag_no_result_uses_jm_text(self):
        catalog = FakeCatalog(search_results=[])
        handler = make_handler(catalog)

        messages = run(handler, "/mwrand 不存在")

        self.assertIn("没有找到与「不存在」相关的漫画", messages[1])
        self.assertIn("特殊符号（如 #）", messages[1])
        self.assertEqual(catalog.detail_calls, [])

    def test_no_tag_empty_uses_jm_text(self):
        catalog = FakeCatalog(sections=[])
        handler = make_handler(catalog)

        messages = run(handler, "/mwrand")

        self.assertIn("排行榜未返回结果", messages[1])
        self.assertIn("/mwrand 关键词", messages[1])
        self.assertEqual(catalog.detail_calls, [])


if __name__ == "__main__":
    unittest.main()
