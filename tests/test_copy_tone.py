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
from astrbot_plugin_manwa.handlers.album import AlbumHandler  # noqa: E402
from astrbot_plugin_manwa.handlers.download import DownloadHandler  # noqa: E402
from astrbot_plugin_manwa.handlers.library import RANK_USAGE, LibraryHandler  # noqa: E402
from astrbot_plugin_manwa.services.access import AccessService  # noqa: E402
from astrbot_plugin_manwa.services.catalog import CatalogService  # noqa: E402


class FakeEvent:
    unified_msg_origin = "test:FriendMessage:1"

    def __init__(self, text):
        self.message_str = text

    @staticmethod
    def get_sender_id():
        return "1"

    @staticmethod
    def plain_result(text):
        return text


class FakeAccess:
    def __init__(self, admin=False, allowed=True):
        self.admin = admin
        self.allowed = allowed

    def check_permission(self, event):
        return self.allowed

    def is_admin(self, event):
        return self.admin

    @staticmethod
    def permission_denied_text(event):
        return "denied"


class FakeMessaging:
    text = SimpleNamespace(
        safe_text=staticmethod(lambda text, convert=True: text),
        restore_tag=staticmethod(lambda keyword: keyword),
    )

    @staticmethod
    def output_text(event, text):
        return text

    @staticmethod
    def plain(event, text):
        return text


class FakePagination:
    def __init__(self):
        self.cleared = 0

    def clear(self, event):
        self.cleared += 1

    def remember(self, *args, **kwargs):
        return None


class EmptyHistory:
    async def list_async(self, user_id):
        return []

    async def load_async(self):
        return {}


class EmptyRankCatalog:
    async def rank(self, rank_type):
        return None


class NoChapterCatalog:
    async def detail(self, raw):
        return Comic(id="5203", title="测试", chapters=[Chapter(id="1", index=1)])


def make_library(catalog=None, history=None, admin=False):
    return LibraryHandler(
        settings=SimpleNamespace(per_page=2, convert_title=True),
        access=FakeAccess(admin=admin),
        catalog=catalog,
        client=None,
        messaging=FakeMessaging(),
        pagination=FakePagination(),
        history=history,
        domains=None,
    )


def collect(async_gen):
    async def run():
        return [message async for message in async_gen]

    return asyncio.run(run())


class EmptyStateCopyTest(unittest.TestCase):
    def test_history_empty_gives_next_step(self):
        messages = collect(
            make_library(history=EmptyHistory()).history(FakeEvent("/mwhis"))
        )
        self.assertIn("还没有下载记录", messages[-1])
        self.assertIn("/mw <书号>", messages[-1])

    def test_history_all_empty_gives_next_step(self):
        messages = collect(
            make_library(history=EmptyHistory(), admin=True).history(
                FakeEvent("/mwhis -all")
            )
        )
        self.assertIn("还没有任何成员的下载记录", messages[-1])
        self.assertIn("/mw <书号>", messages[-1])

    def test_rank_empty_gives_next_step(self):
        messages = collect(
            make_library(catalog=EmptyRankCatalog()).ranking(FakeEvent("/mwrank"))
        )
        self.assertIn("排行榜暂时没有内容", messages[-1])
        self.assertIn("/mws", messages[-1])
        self.assertIn("/mwcat", messages[-1])

    def test_rank_usage_has_example(self):
        messages = collect(
            make_library(catalog=EmptyRankCatalog()).ranking(FakeEvent("/mwrank xx"))
        )
        self.assertEqual(messages[-1], RANK_USAGE)
        self.assertIn("示例：/mwrank new 2", RANK_USAGE)
        self.assertIn("示例：/mwrank", RANK_USAGE)

    def test_search_empty_list_hint_has_next_step(self):
        catalog = CatalogService(
            settings=SimpleNamespace(convert_title=True, list_page_limit=0),
            client=None,
            text=FakeMessaging.text,
            cache=None,
        )
        text = catalog.format_list("搜索：xxx", [], page=1, next_cmd="")
        self.assertIn("没有找到结果", text)
        self.assertIn("/mwcat", text)
        self.assertIn("/mws", text)


class NowStopCopyTest(unittest.TestCase):
    def make_handler(self, admin=False):
        handler = DownloadHandler.__new__(DownloadHandler)
        handler.access = FakeAccess(admin=admin)
        handler.messaging = FakeMessaging()
        handler.settings = SimpleNamespace(max_batch_targets=0)
        handler.progress = SimpleNamespace(
            get_active=lambda user_id: None,
            tasks=lambda user_id: [],
            iter_active=lambda: [],
            all_tasks=lambda: [],
        )
        handler.state = SimpleNamespace(download_tasks={})
        return handler

    def test_now_empty_gives_next_step(self):
        messages = collect(self.make_handler().now(FakeEvent("/mwnow")))
        self.assertIn("当前还没有下载", messages[-1])
        self.assertIn("/mw <书号>", messages[-1])

    def test_now_all_empty_gives_next_step(self):
        messages = collect(self.make_handler(admin=True).now(FakeEvent("/mwnow -all")))
        self.assertIn("当前没有任何用户正在下载", messages[-1])
        self.assertIn("/mwnow", messages[-1])

    def test_stop_empty_gives_next_step(self):
        messages = collect(self.make_handler().stop(FakeEvent("/mwstop")))
        self.assertIn("当前没有正在进行的下载", messages[-1])
        self.assertIn("/mw <书号>", messages[-1])

    def test_stop_all_empty_gives_next_step(self):
        messages = collect(self.make_handler(admin=True).stop(FakeEvent("/mwstop -all")))
        self.assertIn("当前没有任何用户正在下载", messages[-1])
        self.assertIn("/mwnow", messages[-1])


class IdErrorCopyTest(unittest.TestCase):
    def make_album(self):
        return AlbumHandler(
            settings=SimpleNamespace(convert_title=True, send_cover=True, per_page=10),
            access=FakeAccess(),
            catalog=NoChapterCatalog(),
            client=None,
            messaging=FakeMessaging(),
            pagination=FakePagination(),
        )

    def test_mwv_dirty_id_has_example(self):
        messages = collect(self.make_album().view(FakeEvent("/mwv abc")))
        self.assertIn("漫画ID必须是数字", messages[-1])
        self.assertIn("示例：/mwv 552481", messages[-1])

    def test_mwlist_dirty_id_has_example(self):
        messages = collect(self.make_album().chapter_list(FakeEvent("/mwlist abc")))
        self.assertIn("漫画ID必须是数字", messages[-1])
        self.assertIn("示例：/mwlist 552481 2", messages[-1])

    def test_mwv_usage_has_example(self):
        messages = collect(self.make_album().view(FakeEvent("/mwv")))
        self.assertIn("用法：/mwv", messages[-1])
        self.assertIn("/mwv 552481", messages[-1])

    def test_mwlist_usage_has_example(self):
        messages = collect(self.make_album().chapter_list(FakeEvent("/mwlist")))
        self.assertIn("用法：/mwlist", messages[-1])
        self.assertIn("/mwlist 552481", messages[-1])


class AccessCopyTest(unittest.TestCase):
    def test_whitelist_hint_has_example(self):
        settings = SimpleNamespace(allow_group=True, enabled_groups={"999"})
        service = AccessService(settings)

        class GroupEvent:
            @staticmethod
            def get_group_id():
                return "123"

        text = service.permission_denied_text(GroupEvent())
        self.assertIn("enabled_groups", text)
        self.assertIn("示例：enabled_groups=", text)

    def test_group_disabled_hint_has_next_step(self):
        settings = SimpleNamespace(allow_group=False, enabled_groups=set())
        service = AccessService(settings)

        class GroupEvent:
            @staticmethod
            def get_group_id():
                return "123"

        text = service.permission_denied_text(GroupEvent())
        self.assertIn("请私聊使用", text)


if __name__ == "__main__":
    unittest.main()
