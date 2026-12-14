import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core.client import ManwaClient, ManwaError  # noqa: E402
from astrbot_plugin_manwa.core.models import Comic  # noqa: E402
from astrbot_plugin_manwa.handlers.search import SearchHandler  # noqa: E402
from astrbot_plugin_manwa.services.catalog import CatalogService  # noqa: E402
from astrbot_plugin_manwa.services.messaging import MessagingService  # noqa: E402
from astrbot_plugin_manwa.services.pagination import PageSessionService  # noqa: E402
from astrbot_plugin_manwa.services.text import TextService  # noqa: E402


class FakeEvent:
    unified_msg_origin = "test:FriendMessage:1"

    def __init__(self, message_str):
        self.message_str = message_str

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


class FakeCatalog:
    search_error = staticmethod(CatalogService.search_error)
    view_error = staticmethod(CatalogService.view_error)

    def __init__(self, comics=None, has_next=False, exc=None, detail_comic=None, detail_exc=None):
        self.comics = comics or []
        self.has_next = has_next
        self.exc = exc
        self.detail_comic = detail_comic
        self.detail_exc = detail_exc
        self.search_calls = []
        self.detail_calls = []

    async def search_page(self, keyword, page=1):
        self.search_calls.append((keyword, page))
        if self.exc:
            raise self.exc
        return self.comics, self.has_next

    async def browse_page(self, tag="", page=1):
        if self.exc:
            raise self.exc
        return self.comics, self.has_next

    async def detail(self, book_id):
        self.detail_calls.append(book_id)
        if self.detail_exc:
            raise self.detail_exc
        return self.detail_comic

    @staticmethod
    def format_detail(comic):
        return f"详情：{comic.id}"

    @staticmethod
    def format_list(title, comics, page, next_cmd="", note=""):
        return f"{title}\n第{page}页\n{next_cmd}"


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
        numeric_search_as_album=False,
        sensitive_filter=False,
        custom_sensitive_map={},
        convert_title=False,
        page_turn_timeout=60,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def make_handler(catalog, settings=None, pagination=None):
    settings = settings or make_settings()
    text = TextService(settings)
    return SearchHandler(
        settings=settings,
        access=FakeAccess(),
        catalog=catalog,
        messaging=MessagingService(settings, text),
        pagination=pagination or FakePagination(),
    )


def collect(handler, event):
    async def run():
        return [item async for item in handler.site(event)]

    return asyncio.run(run())


def collect_tag(handler, event):
    async def run():
        return [item async for item in handler.tag(event)]

    return asyncio.run(run())


class MwsSearchTest(unittest.TestCase):
    def test_page_must_be_positive_integer(self):
        self.assertEqual(SearchHandler._keyword_page(["魔咒", "2"]), ("魔咒", 2))
        self.assertEqual(SearchHandler._keyword_page(["0"]), ("0", 1))
        for bad in ("0", "-2"):
            with self.assertRaises(ValueError):
                SearchHandler._keyword_page(["魔咒", bad])

    def test_site_sends_progress_and_clears_old_session(self):
        pagination = FakePagination()
        catalog = FakeCatalog([Comic(id="1", title="测试")], has_next=False)
        event = FakeEvent("/mws 魔咒")
        messages = collect(make_handler(catalog, pagination=pagination), event)
        self.assertTrue(messages[0].startswith("🔍 全站搜索魔咒（第1页）..."))
        self.assertEqual(pagination.cleared, 1)
        self.assertEqual(pagination.calls, [("", 1, False, None)])
        self.assertNotIn("下一页", messages[-1])

    def test_next_command_uses_placeholder_for_sensitive_keyword(self):
        pagination = FakePagination()
        settings = make_settings(
            sensitive_filter=True,
            custom_sensitive_map={"魔咒": "mozhou"},
        )
        catalog = FakeCatalog([Comic(id="1", title="测试")], has_next=True)
        messages = collect(
            make_handler(catalog, settings=settings, pagination=pagination),
            FakeEvent("/mws 魔咒"),
        )
        self.assertIn("/mws <关键词> 2", messages[-1])
        self.assertNotIn("/mws 魔咒 2", messages[-1])
        self.assertEqual(pagination.calls[0][0], "/mws 魔咒 2")

    def test_builtin_rule_masks_progress_and_next_command(self):
        # 配置表里没有“巨乳”时，内置 .乳 规则也要把提示行和结果标题换成 juru
        pagination = FakePagination()
        settings = make_settings(sensitive_filter=True, custom_sensitive_map={})
        catalog = FakeCatalog([Comic(id="1", title="明明我喜欢巨乳")], has_next=True)
        messages = collect(
            make_handler(catalog, settings=settings, pagination=pagination),
            FakeEvent("/mws 巨乳"),
        )
        self.assertTrue(messages[0].startswith("🔍 全站搜索juru（第1页）..."))
        self.assertNotIn("巨乳", messages[-1])
        self.assertIn("/mws <关键词> 2", messages[-1])
        self.assertEqual(pagination.calls[0][0], "/mws 巨乳 2")

    def test_tag_next_command_uses_restorable_pinyin(self):
        pagination = FakePagination()
        settings = make_settings(
            sensitive_filter=True,
            custom_sensitive_map={"人妻": "renqi"},
        )
        catalog = FakeCatalog([Comic(id="1", title="测试")], has_next=True)
        messages = collect_tag(
            make_handler(catalog, settings=settings, pagination=pagination),
            FakeEvent("/mwt 人妻"),
        )
        self.assertIn("/mwt renqi 2", messages[-1])
        self.assertNotIn("/mwt <关键词> 2", messages[-1])
        self.assertEqual(pagination.calls[0][0], "/mwt 人妻 2")

    def test_numeric_search_miss_does_not_fall_back_to_search(self):
        catalog = FakeCatalog(detail_exc=ManwaError("未取到 /book/9999999999 的详情"))
        settings = make_settings(numeric_search_as_album=True)
        messages = collect(
            make_handler(catalog, settings=settings),
            FakeEvent("/mws 9999999999"),
        )
        self.assertEqual(messages, ["❌ 查无此本/话，请检查 ID 是否正确"])
        self.assertEqual(catalog.detail_calls, ["9999999999"])
        self.assertEqual(catalog.search_calls, [])

    def test_numeric_search_network_error_is_not_reported_as_missing(self):
        catalog = FakeCatalog(detail_exc=ManwaError("源站不可达：全部域名失败"))
        settings = make_settings(numeric_search_as_album=True)
        messages = collect(
            make_handler(catalog, settings=settings),
            FakeEvent("/mws 9999999999"),
        )
        self.assertIn("❌ 网络请求全部失败", messages[-1])
        self.assertEqual(catalog.search_calls, [])

    def test_numeric_search_hit_returns_detail_without_search(self):
        catalog = FakeCatalog(detail_comic=Comic(id="5203", title="测试"))
        settings = make_settings(numeric_search_as_album=True)
        messages = collect(
            make_handler(catalog, settings=settings),
            FakeEvent("/mws 5203"),
        )
        self.assertEqual(messages, ["详情：5203"])
        self.assertEqual(catalog.search_calls, [])

    def test_search_error_is_classified(self):
        catalog = FakeCatalog(exc=ManwaError("源站不可达：全部域名失败"))
        messages = collect(make_handler(catalog), FakeEvent("/mws 魔咒"))
        self.assertIn("❌ 网络请求全部失败", messages[-1])
        self.assertNotIn("⚠️", messages[-1])

    def test_last_page_keeps_at_last_page_session(self):
        settings = make_settings(page_turn_timeout=60)
        state = SimpleNamespace(page_sessions={})
        pagination = PageSessionService(settings, state)
        event = FakeEvent("/mws 魔咒")
        pagination.remember(event, "", 3, False)
        self.assertTrue(pagination.get(event)["at_last_page"])

    def test_client_search_page_reads_has_next(self):
        async def fake_fetch(path):
            if "page=2" in path:
                return '<ul class="pagination2"><li>上一页</li><li>16</li></ul>'
            return '<ul class="pagination2"><li>1</li><li>下一页</li></ul>'

        client = SimpleNamespace(fetch=fake_fetch, _cards_to_comics=lambda cards: [])
        self.assertEqual(
            asyncio.run(ManwaClient.search_page(client, "魔咒", 1)),
            ([], True),
        )
        self.assertEqual(
            asyncio.run(ManwaClient.search_page(client, "魔咒", 2)),
            ([], False),
        )


if __name__ == "__main__":
    unittest.main()
