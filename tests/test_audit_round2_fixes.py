# -*- coding: utf-8 -*-
"""第二轮对抗性审计修复的回归用例。"""

import asyncio
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core import parsing  # noqa: E402
from astrbot_plugin_manwa.core.config import normalize_host  # noqa: E402
from astrbot_plugin_manwa.handlers.download import DownloadHandler  # noqa: E402
from astrbot_plugin_manwa.services.history import HistoryService  # noqa: E402
from astrbot_plugin_manwa.services.pagination import PageSessionService  # noqa: E402


class FakeEvent:
    def __init__(self, umo="u", sender="1"):
        self.unified_msg_origin = umo
        self._sender = sender

    def get_sender_id(self):
        return self._sender


class HostNormalizeTest(unittest.TestCase):
    def test_rejects_whitespace_and_invalid_chars(self):
        self.assertEqual(normalize_host("http://a b"), "")
        self.assertEqual(normalize_host("bad_host"), "")
        self.assertEqual(normalize_host("a..b"), "")
        self.assertEqual(normalize_host(""), "")

    def test_keeps_valid_forms(self):
        self.assertEqual(normalize_host("MANWARP.CC."), "manwarp.cc")
        self.assertEqual(normalize_host("[2001:db8::1]:8443"), "2001:db8::1")
        self.assertEqual(normalize_host("2001:db8::1"), "2001:db8::1")
        self.assertEqual(normalize_host("https://[::1]:8443/x"), "::1")
        self.assertEqual(normalize_host("xn--fiqs8s"), "xn--fiqs8s")

    def test_ip_literals_are_strict(self):
        self.assertEqual(normalize_host("fe80::1%eth0"), "")
        self.assertEqual(normalize_host("010.1.1.1"), "")
        self.assertEqual(normalize_host("[::1]extra"), "")


class HistorySanitizeTest(unittest.TestCase):
    def test_non_list_entry_is_sanitized_on_read(self):
        tmp = tempfile.mkdtemp(prefix="mw-r2-h-")
        service = HistoryService(SimpleNamespace(data_dir=Path(tmp), history_max=10))
        service.path.write_text('{"u": {"x": 1}, "v": "oops"}', encoding="utf-8")

        self.assertEqual(service.list("u"), [])
        loaded = service.load()
        self.assertEqual(loaded["u"], [])
        self.assertEqual(loaded["v"], [])


class PaginationCleanupTest(unittest.TestCase):
    def test_remember_prunes_expired_sessions(self):
        state = SimpleNamespace(page_sessions={})
        service = PageSessionService(SimpleNamespace(page_turn_timeout=1), state)
        old = FakeEvent("old", "1")
        service.remember(old, "/mwnext", 1, True)
        state.page_sessions[service.key(old)]["expires_at"] = time.monotonic() - 1

        service.remember(FakeEvent("new", "2"), "/mwnext", 1, True)

        self.assertEqual(len(state.page_sessions), 1)
        self.assertIn(("new", "2"), state.page_sessions)


class ParsingNoneTest(unittest.TestCase):
    def test_none_input_does_not_raise(self):
        self.assertEqual(parsing.parse_cards(None), [])
        self.assertEqual(parsing.parse_pagination(None), {"current": 1, "pages": [], "has_next": False})
        self.assertEqual(parsing.parse_chapters(None), [])
        detail = parsing.parse_detail(None)
        self.assertEqual(detail["title"], "")
        self.assertEqual(detail["tags"], [])
        self.assertEqual(parsing.parse_images(None), [])
        self.assertEqual(parsing.parse_category_tags(None), [])
        self.assertEqual(parsing.parse_rank_sections(None), [])


class QuotaReleaseOnSendTest(unittest.TestCase):
    def _handler(self, messaging):
        handler = DownloadHandler.__new__(DownloadHandler)
        handler.messaging = messaging
        handler.quota = SimpleNamespace(released=0, release=lambda n: setattr(handler.quota, "released", handler.quota.released + n))
        return handler

    def test_release_when_messaging_raises(self):
        class Messaging:
            def file(self, *_args, **_kwargs):
                raise RuntimeError("send failed")

        handler = self._handler(Messaging())

        async def run():
            generator = handler._yield_file(FakeEvent(), Path("x.zip"), "note")
            with self.assertRaises(RuntimeError):
                await generator.__anext__()

        asyncio.run(run())
        self.assertEqual(handler.quota.released, 1)

    def test_release_when_consumer_cancels(self):
        class Messaging:
            def file(self, *_args, **_kwargs):
                return "FILE"

        handler = self._handler(Messaging())

        async def run():
            generator = handler._yield_file(FakeEvent(), Path("x.zip"), "note")
            self.assertEqual(await generator.__anext__(), "FILE")
            with self.assertRaises(asyncio.CancelledError):
                await generator.athrow(asyncio.CancelledError())

        asyncio.run(run())
        self.assertEqual(handler.quota.released, 1)

    def test_no_release_on_success(self):
        class Messaging:
            def file(self, *_args, **_kwargs):
                return "FILE"

        handler = self._handler(Messaging())

        async def run():
            generator = handler._yield_file(FakeEvent(), Path("x.zip"), "note")
            await generator.__anext__()
            with self.assertRaises(StopAsyncIteration):
                await generator.__anext__()

        asyncio.run(run())
        self.assertEqual(handler.quota.released, 0)


if __name__ == "__main__":
    unittest.main()
