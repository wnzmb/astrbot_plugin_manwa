import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core.models import Chapter, Comic  # noqa: E402
from astrbot_plugin_manwa.handlers.album import AlbumHandler  # noqa: E402
from astrbot_plugin_manwa.services.messaging import MessagingService  # noqa: E402
from astrbot_plugin_manwa.services.pagination import PageSessionService  # noqa: E402


class FakeEvent:
    unified_msg_origin = "test:FriendMessage:1"

    def __init__(self):
        self.message_str = "/mwlist 552481"
        self.sent = []

    @staticmethod
    def get_sender_id():
        return "1"

    async def send(self, chain):
        self.sent.append(chain)

    @staticmethod
    def plain_result(text):
        return text


class FakeMessaging:
    output_text = staticmethod(lambda event, text: text)
    plain = staticmethod(lambda event, text: text)
    log_pos = staticmethod(lambda: 0)
    log_has_violation = staticmethod(lambda mark: False)
    is_violation_error = staticmethod(MessagingService.is_violation_error)

    @staticmethod
    def build_chain(event, command, text, force_text=False):
        import astrbot.api.message_components as Comp

        return [Comp.Plain(text)]


class FakeCatalog:
    @staticmethod
    async def detail(raw):
        return Comic(id="552481", title="测试漫画", chapters=[Chapter(id="1", index=1)])

    @staticmethod
    async def enrich_chapter_pages(comic, chunk, start_index=1):
        return None

    @staticmethod
    def schedule_page_prefetch(comic, chapters, start, per_page):
        return None

    @staticmethod
    def chapter_page(comic, page):
        return "第1话 [MW1] 测试（1页）", 1, ""


class FakePagination:
    def __init__(self):
        self.calls = []

    def remember(self, event, next_command, page, has_next, total_pages=None):
        self.calls.append((next_command, page, has_next, total_pages))


class ViewCatalog(FakeCatalog):
    def __init__(self):
        self.detail_calls = []
        self.page_calls = 0

    async def detail(self, raw):
        self.detail_calls.append(raw)
        return Comic(
            id="552481",
            title="测试漫画",
            author="",
            tags=[],
            chapters=[Chapter(id="1", index=1)],
        )

    @staticmethod
    def format_detail(comic, show_author=True, show_tags=True):
        return f"DETAIL:{show_author}:{show_tags}"

    def schedule_page_prefetch(self, comic, chapters, start, per_page):
        self.page_calls += 1


class ViewHandlerTest(unittest.TestCase):
    def make_handler(self, send_cover=True):
        settings = SimpleNamespace(
            per_page=10,
            convert_title=False,
            send_cover=send_cover,
        )
        catalog = ViewCatalog()
        handler = AlbumHandler(
            settings=settings,
            access=SimpleNamespace(check_permission=lambda event: True),
            catalog=catalog,
            client=None,
            messaging=FakeMessaging(),
            pagination=FakePagination(),
        )
        return handler, catalog

    def test_view_rejects_dirty_id_before_request(self):
        handler, catalog = self.make_handler()
        event = FakeEvent()
        event.message_str = "/mwv abc552481"

        async def run():
            return [message async for message in handler.view(event)]

        messages = asyncio.run(run())
        self.assertIn("❌ 漫画ID必须是数字：abc552481", messages[0])
        self.assertEqual(catalog.detail_calls, [])

    def test_view_strips_mw_prefix_and_keeps_options(self):
        handler, catalog = self.make_handler()
        event = FakeEvent()
        event.message_str = "/mwv MW552481 -pic"

        async def run():
            return [message async for message in handler.view(event)]

        messages = asyncio.run(run())
        self.assertEqual(messages[0], "🔍 查询 MW552481 ...（不发封面）")
        self.assertEqual(messages[1], "DETAIL:True:True")
        self.assertEqual(catalog.detail_calls, ["552481"])

    def test_view_skips_cover_when_global_switch_off(self):
        handler, _catalog = self.make_handler(send_cover=False)
        event = FakeEvent()
        event.message_str = "/mwv 552481"
        handler._send_cover = lambda event, comic: self.fail("不应调用封面")

        async def run():
            return [message async for message in handler.view(event)]

        self.assertEqual(asyncio.run(run())[1], "DETAIL:True:True")

    def test_chapter_list_rejects_dirty_id_before_request(self):
        handler, catalog = self.make_handler()
        event = FakeEvent()
        event.message_str = "/mwlist abc552481"

        async def run():
            return [message async for message in handler.chapter_list(event)]

        messages = asyncio.run(run())
        self.assertIn("❌ 漫画ID必须是数字：abc552481", messages[0])
        self.assertEqual(catalog.detail_calls, [])

    def test_chapter_list_sends_chain_directly_and_remembers_total_pages(self):
        settings = SimpleNamespace(per_page=10)
        pagination = FakePagination()
        handler = AlbumHandler(
            settings=settings,
            access=SimpleNamespace(check_permission=lambda event: True),
            catalog=FakeCatalog(),
            client=None,
            messaging=FakeMessaging(),
            pagination=pagination,
        )
        event = FakeEvent()

        async def run():
            return [message async for message in handler.chapter_list(event)]

        messages = asyncio.run(run())
        self.assertEqual(messages, ["📚 获取 MW552481 的话列表..."])
        self.assertEqual(len(event.sent), 1)
        self.assertEqual(event.sent[0].chain[0].text, "第1话 [MW1] 测试（1页）")
        self.assertEqual(pagination.calls, [("/mwlist 552481 2", 1, False, 1)])

    def test_is_violation_error_checks_cause_chain(self):
        root = Exception("send failed: 40034006")
        err = RuntimeError("outer")
        err.__cause__ = root
        self.assertTrue(MessagingService.is_violation_error(err))
        self.assertFalse(MessagingService.is_violation_error(RuntimeError("timeout")))

    def test_log_has_violation_only_reads_new_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "backend.log"
            log.write_text("旧日志：消息内容违规\n", encoding="utf-8")
            svc = MessagingService(SimpleNamespace(convert_title=False), None)
            svc.backend_log_path = lambda: log
            offset = svc.log_pos()
            with log.open("a", encoding="utf-8") as f:
                f.write("新日志：发送成功\n")
            self.assertFalse(svc.log_has_violation(offset))
            with log.open("a", encoding="utf-8") as f:
                f.write("ERROR 消息内容违规\n")
            self.assertTrue(svc.log_has_violation(offset))

    def test_remember_keeps_total_pages_on_last_page(self):
        settings = SimpleNamespace(page_turn_timeout=60)
        state = SimpleNamespace(page_sessions={})
        svc = PageSessionService(settings, state)
        svc.remember(FakeEvent(), "/mwlist 552481 6", 5, False, total_pages=5)
        session = svc.get(FakeEvent())
        self.assertEqual(session["page"], 5)
        self.assertEqual(session["total_pages"], 5)
        self.assertTrue(session["at_last_page"])
        self.assertEqual(session["next_command"], "")


if __name__ == "__main__":
    unittest.main()
