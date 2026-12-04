import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core.client import ManwaError  # noqa: E402
from astrbot_plugin_manwa.handlers.library import LibraryHandler  # noqa: E402
from astrbot_plugin_manwa.services.catalog import CatalogService  # noqa: E402
from astrbot_plugin_manwa.services.messaging import MessagingService  # noqa: E402
from astrbot_plugin_manwa.services.pagination import PageSessionService  # noqa: E402
from astrbot_plugin_manwa.services.text import TextService  # noqa: E402


class FakeEvent:
    unified_msg_origin = "test:FriendMessage:1"

    def __init__(self, message_str):
        self.message_str = message_str
        self.sent = []

    @staticmethod
    def get_sender_id():
        return "1"

    @staticmethod
    def plain_result(text):
        return text


class FakeAccess:
    @staticmethod
    def check_permission(event):
        return True

    @staticmethod
    def permission_denied_text(event):
        return "denied"


class FakePagination:
    def __init__(self):
        self.cleared = 0
        self.calls = []

    def clear(self, event):
        self.cleared += 1

    def remember(self, event, next_command, page, has_next, total_pages=None):
        self.calls.append((next_command, page, has_next, total_pages))


def make_settings(**overrides):
    values = dict(
        per_page=2,
        convert_title=False,
        sensitive_filter=False,
        custom_sensitive_map={},
        page_turn_timeout=60,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


class FakeCatalog:
    def __init__(self, settings, section=None, exc=None):
        self.settings = settings
        self.text = TextService(settings)
        self.section = section
        self.exc = exc
        self.rank_calls = []

    async def rank(self, rank_type="hot"):
        self.rank_calls.append(rank_type)
        if self.exc:
            raise self.exc
        return self.section

    format_rank = CatalogService.format_rank
    list_error = staticmethod(CatalogService.list_error)


def make_section():
    return {
        "type": "hot",
        "name": "人气榜",
        "items": [
            {"id": "201", "title": "人气一"},
            {"id": "202", "title": "人气二"},
            {"id": "203", "title": "人气三"},
        ],
    }


def make_handler(message, section=None, exc=None):
    settings = make_settings()
    catalog = FakeCatalog(settings, section=section, exc=exc)
    pagination = FakePagination()
    handler = LibraryHandler(
        settings=settings,
        access=FakeAccess(),
        catalog=catalog,
        client=None,
        messaging=MessagingService(settings, catalog.text),
        pagination=pagination,
        history=None,
        domains=None,
    )
    event = FakeEvent(message)
    return handler, pagination, event, catalog


def collect(handler, event):
    async def run():
        return [item async for item in handler.ranking(event)]

    return asyncio.run(run())


class MwRankTest(unittest.TestCase):
    def test_rank_page_has_prompt_and_result(self):
        handler, pagination, event, catalog = make_handler("/mwrank 2", make_section())
        messages = collect(handler, event)
        self.assertEqual(messages[0], "🏆 获取人气榜 第2页...")
        self.assertIn("第 2/2 页", messages[-1])
        self.assertIn("[MW203]", messages[-1])
        self.assertEqual(catalog.rank_calls, ["hot"])
        self.assertEqual(pagination.cleared, 1)

    def test_rank_rejects_zero_page(self):
        handler, pagination, event, catalog = make_handler("/mwrank hot 0", make_section())
        messages = collect(handler, event)
        self.assertIn("页码必须是大于 0 的整数", messages[-1])
        self.assertEqual(catalog.rank_calls, [])
        self.assertEqual(pagination.cleared, 1)

    def test_rank_rejects_duplicate_page(self):
        handler, _pagination, event, catalog = make_handler("/mwrank hot 2 3", make_section())
        messages = collect(handler, event)
        self.assertIn("类型和页码各填一个", messages[-1])
        self.assertEqual(catalog.rank_calls, [])

    def test_rank_rejects_duplicate_type(self):
        handler, _pagination, event, catalog = make_handler("/mwrank hot new", make_section())
        messages = collect(handler, event)
        self.assertIn("榜单类型只能填一个", messages[-1])
        self.assertEqual(catalog.rank_calls, [])

    def test_rank_out_of_range_does_not_clamp(self):
        handler, _pagination, event, _catalog = make_handler("/mwrank hot 9", make_section())
        messages = collect(handler, event)
        self.assertIn("第9页没有更多了（共 3 本，最多 2 页）", messages[-1])
        self.assertNotIn("[MW201]", messages[-1])

    def test_rank_error_uses_cross_mark(self):
        handler, _pagination, event, _catalog = make_handler(
            "/mwrank hot", exc=ManwaError("源站不可达：全部域名失败")
        )
        messages = collect(handler, event)
        self.assertIn("❌ 网络请求全部失败", messages[-1])
        self.assertNotIn("⚠️", messages[-1])

    def test_rank_route_is_registered(self):
        self.assertEqual(PageSessionService.ROUTES.get("mwrank"), "mw_ranking")


if __name__ == "__main__":
    unittest.main()
