import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.handlers.navigation import NavigationHandler  # noqa: E402
from astrbot_plugin_manwa.services.pagination import PageSessionService  # noqa: E402


class FakeEvent:
    unified_msg_origin = "webchat:test"

    def get_sender_id(self):
        return "user-1"


class FakeAccess:
    def __init__(self, allowed=True):
        self.allowed = allowed

    def check_permission(self, _event):
        return self.allowed

    @staticmethod
    def permission_denied_text(_event):
        return "denied"


class FakeMessaging:
    @staticmethod
    def plain(_event, text):
        return text


async def collect(agen):
    return [item async for item in agen]


class MwNextNavigationTest(unittest.TestCase):
    def make_nav(self, allowed=True):
        settings = SimpleNamespace(page_turn_timeout=60)
        state = SimpleNamespace(page_sessions={})
        pagination = PageSessionService(settings, state)
        return NavigationHandler(FakeAccess(allowed), pagination, FakeMessaging(), {}), pagination

    def test_no_session_lists_mw_commands(self):
        nav, _pagination = self.make_nav()
        messages = asyncio.run(collect(nav.next(FakeEvent())))
        self.assertEqual(len(messages), 1)
        self.assertIn("/mwlist", messages[0])
        self.assertIn("/mwhis", messages[0])
        self.assertIn("/mwrank", messages[0])

    def test_last_page_clears_and_warns(self):
        nav, pagination = self.make_nav()
        event = FakeEvent()
        pagination.remember(event, "/mwlist 1 2", 1, False, total_pages=1)
        messages = asyncio.run(collect(nav.next(event)))
        self.assertEqual(messages, ["已经是最后一页了"])
        self.assertIsNone(pagination.get(event))

    def test_success_clears_session_before_follow(self):
        nav, pagination = self.make_nav()
        event = FakeEvent()
        pagination.remember(event, "/mwlist 1 2", 1, True, total_pages=2)
        seen = {}

        async def handler(proxy):
            seen["session"] = pagination.get(event)
            seen["message"] = proxy.message_str
            yield "page-2"

        nav.routes["mw_chapter_list"] = handler
        messages = asyncio.run(collect(nav.next(event)))
        self.assertEqual(messages, ["page-2"])
        self.assertIsNone(seen["session"])
        self.assertEqual(seen["message"], "/mwlist 1 2")

    def test_unknown_handler_is_silent_and_clears(self):
        nav, pagination = self.make_nav()
        event = FakeEvent()
        pagination.remember(event, "/unknown 2", 1, True, total_pages=2)
        messages = asyncio.run(collect(nav.next(event)))
        self.assertEqual(messages, [])
        self.assertIsNone(pagination.get(event))

    def test_whitespace_command_is_silent(self):
        nav, pagination = self.make_nav()
        event = FakeEvent()
        key = pagination.key(event)
        pagination.state.page_sessions[key] = {
            "next_command": "   ",
            "page": 1,
            "total_pages": 2,
            "at_last_page": False,
            "expires_at": 10**12,
        }
        messages = asyncio.run(collect(nav.next(event)))
        self.assertEqual(messages, [])
        self.assertIsNone(pagination.get(event))

    def test_keyword_no_permission_is_silent(self):
        nav, pagination = self.make_nav(allowed=False)
        event = FakeEvent()
        pagination.remember(event, "/mwlist 1 2", 1, True, total_pages=2)
        messages = asyncio.run(collect(nav.next_keyword(event)))
        self.assertEqual(messages, [])

    def test_keyword_last_page_clears_and_warns(self):
        nav, pagination = self.make_nav()
        event = FakeEvent()
        pagination.remember(event, "/mwlist 1 2", 1, False, total_pages=1)
        messages = asyncio.run(collect(nav.next_keyword(event)))
        self.assertEqual(messages, ["已经是最后一页了"])
        self.assertIsNone(pagination.get(event))


if __name__ == "__main__":
    unittest.main()
