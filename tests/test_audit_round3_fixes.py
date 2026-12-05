# -*- coding: utf-8 -*-
"""第三轮对抗性审计修复的回归用例。"""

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

from astrbot_plugin_manwa.handlers.navigation import NavigationHandler  # noqa: E402
from astrbot_plugin_manwa.services.access import AccessService  # noqa: E402
from astrbot_plugin_manwa.services.history import HistoryService  # noqa: E402


class EventWithGroup:
    def __init__(self, group_id):
        self.group_id = group_id

    def get_group_id(self):
        return self.group_id


class EventWithoutGroup:
    pass


class EventRaisingGroup:
    def get_group_id(self):
        raise RuntimeError("not a group event")


class HistoryEntryLevelTest(unittest.TestCase):
    def test_scalar_entries_are_dropped(self):
        tmp = tempfile.mkdtemp(prefix="mw-r3-h-")
        service = HistoryService(SimpleNamespace(data_dir=Path(tmp), history_max=10))
        service.path.write_text(
            '{"u": ["bad", {"id": "2"}, 3, null]}', encoding="utf-8"
        )
        self.assertEqual(service.list("u"), [{"id": "2"}])
        self.assertEqual(service.load()["u"], [{"id": "2"}])


class AccessFailClosedTest(unittest.TestCase):
    def test_private_event_allowed(self):
        service = AccessService(SimpleNamespace(allow_group=False, enabled_groups=[]))
        self.assertTrue(service.check_permission(EventWithGroup(None)))

    def test_group_event_respects_switch(self):
        service = AccessService(SimpleNamespace(allow_group=False, enabled_groups=[]))
        self.assertFalse(service.check_permission(EventWithGroup("123")))

    def test_missing_or_raising_group_method_is_denied(self):
        service = AccessService(SimpleNamespace(allow_group=True, enabled_groups=[]))
        self.assertFalse(service.check_permission(EventWithoutGroup()))
        self.assertFalse(service.check_permission(EventRaisingGroup()))
        self.assertIn("无法确认", service.permission_denied_text(EventWithoutGroup()))


class NavigationFailureTest(unittest.TestCase):
    def test_follow_yields_friendly_error(self):
        class Messaging:
            def plain(self, _event, text):
                return text

        class Pagination:
            def handler_name(self, _command):
                return "mw_list"

        def broken(_event):
            async def run():
                yield "first"
                raise RuntimeError("boom")

            return run()

        handler = NavigationHandler(
            access=None,
            pagination=Pagination(),
            messaging=Messaging(),
            routes={"mw_list": broken},
        )

        async def run():
            return [
                item
                async for item in handler.follow(
                    EventWithGroup(None), {"next_command": "/mwlist 2"}
                )
            ]

        messages = asyncio.run(run())
        self.assertEqual(messages[0], "first")
        self.assertIn("翻页失败", messages[1])
        self.assertIn("RuntimeError", messages[1])


if __name__ == "__main__":
    unittest.main()
