import asyncio
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

import astrbot.api.message_components as Comp  # noqa: E402

from astrbot_plugin_manwa.core.models import Chapter, Comic  # noqa: E402
from astrbot_plugin_manwa.handlers.subscribe import SubscribeHandler  # noqa: E402
from astrbot_plugin_manwa.services.messaging import MessagingService  # noqa: E402
from astrbot_plugin_manwa.services.subscriptions import (  # noqa: E402
    FAIL_BACKOFF_CAP_SECONDS,
    SubscriptionError,
    SubscriptionService,
)


class FakeSettings:
    def __init__(self, path, interval=3600):
        self.data_dir = path
        self.subscribe_interval = interval
        self.subscription_push_limit = 10
        self.convert_title = False


class FakeText:
    def safe_text(self, text, *_args):
        return text


class _MaskingText:
    """模拟 TextService 新分工：safe_text 只做繁简，mask_sensitive 才替换。"""

    def safe_text(self, text, *_args):
        return text

    def mask_sensitive(self, text):
        return str(text).replace("巨乳", "juru")


class _RecordingRenderer:
    def __init__(self, result=(b"PNG",)):
        self.result = result
        self.calls = []

    def render(self, text):
        self.calls.append(text)
        return list(self.result) if self.result else None


class FakeCatalog:
    def __init__(self, comic=None, error=None):
        self.comic = comic
        self.error = error
        self.calls = 0

    async def detail(self, _book_id):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.comic


class FakeClient:
    def __init__(self, context=None, error=None):
        self.context = context
        self.error = error

    async def chapter_context(self, _chapter_id):
        if self.error is not None:
            raise self.error
        return self.context or {}


class FakeState:
    def __init__(self):
        self._lock = asyncio.Lock()

    def lock(self, _name):
        return self._lock


class FakeContext:
    def __init__(self):
        self.sent = []

    async def send_message(self, umo, chain):
        self.sent.append((umo, chain))
        return True


def make_comic(chapters=None):
    return Comic(
        id="123",
        title="测试漫画",
        update_time="2026-12-05",
        chapters=(
            [Chapter(id="1", title="第1话", index=1)]
            if chapters is None
            else chapters
        ),
    )


class SubscriptionServiceTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.path = Path(self.temp_dir.name) / "subscriptions.json"
        self.state = FakeState()
        self.context = FakeContext()

    def service(self, catalog, client=None, interval=3600, messaging=None):
        return SubscriptionService(
            FakeSettings(Path(self.temp_dir.name), interval),
            client or FakeClient(),
            catalog,
            self.state,
            self.context,
            FakeText(),
            messaging,
        )

    def read_data(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_add_normalizes_mw_prefix_and_reports_baseline_update(self):
        service = self.service(FakeCatalog(make_comic()), interval=0)

        first = asyncio.run(service.add("u", "MW123"))
        second = asyncio.run(service.add("u", "123"))

        self.assertIn("✅ 已订阅", first)
        self.assertIn("不会推送", first)
        self.assertIn("🔄 已更新订阅基线", second)
        self.assertEqual(self.read_data()["u"]["123"]["ids"], ["1"])

    def test_add_rejects_chapter_id_with_parent_hint(self):
        client = FakeClient(context={"book_id": "456"})
        service = self.service(FakeCatalog(error=RuntimeError("not found")), client)

        with self.assertRaises(SubscriptionError) as ctx:
            asyncio.run(service.add("u", "P123"))

        self.assertIn("章节ID", str(ctx.exception))
        self.assertIn("MW456", str(ctx.exception))

    def test_add_rejects_empty_chapter_list(self):
        service = self.service(FakeCatalog(make_comic(chapters=[])))

        with self.assertRaises(SubscriptionError) as ctx:
            asyncio.run(service.add("u", "123"))

        self.assertIn("没有话列表", str(ctx.exception))

    def test_remove_normalizes_id_and_cleans_empty_session(self):
        self.path.write_text(
            json.dumps({"u": {"123": {"title": "测试", "ids": ["1"]}}}),
            encoding="utf-8",
        )
        service = self.service(FakeCatalog())

        text = asyncio.run(service.remove("u", "MW123"))

        self.assertIn("✅ 已取消订阅 MW123", text)
        self.assertEqual(self.read_data(), {})

    def test_non_dict_file_is_empty(self):
        self.path.write_text(json.dumps([]), encoding="utf-8")
        service = self.service(FakeCatalog())

        self.assertEqual(
            service.list_text("u"),
            "当前会话还没有订阅。\n"
            "用法：/mwsub <书号> 订阅更新（示例：/mwsub 5203）",
        )

    def test_check_failure_sets_backoff_and_skips_next_round(self):
        self.path.write_text(
            json.dumps({"u": {"123": {"title": "测试", "ids": ["1"]}}}),
            encoding="utf-8",
        )
        catalog = FakeCatalog(error=RuntimeError("404"))
        service = self.service(catalog)

        with mock.patch(
            "astrbot_plugin_manwa.services.subscriptions.asyncio.sleep",
            new=mock.AsyncMock(),
        ):
            async def check_twice():
                await service.check_once()
                info = self.read_data()["u"]["123"]
                self.assertEqual(info["fails"], 1)
                self.assertGreater(info["next_check_at"], 0)
                await service.check_once()
                return info

            info = asyncio.run(check_twice())

        self.assertEqual(catalog.calls, 1)
        delay = info["next_check_at"] - time.time()
        self.assertLessEqual(delay, FAIL_BACKOFF_CAP_SECONDS)

    def test_check_pushes_new_chapters_in_jm_style(self):
        self.path.write_text(
            json.dumps({"u": {"123": {"title": "测试漫画", "ids": ["1"]}}}),
            encoding="utf-8",
        )
        comic = make_comic(
            [
                Chapter(id="1", title="第1话", index=1),
                Chapter(id="2", title="第2话", index=2),
            ]
        )
        service = self.service(FakeCatalog(comic))

        with mock.patch(
            "astrbot_plugin_manwa.services.subscriptions.asyncio.sleep",
            new=mock.AsyncMock(),
        ):
            asyncio.run(service.check_once())

        self.assertEqual(len(self.context.sent), 1)
        text = self.context.sent[0][1].chain[0].text
        self.assertIn("🔔 订阅更新：《测试漫画》新增 1 话", text)
        self.assertIn("第2话", text)
        self.assertIn("/mwv 123 查看详情", text)
        self.assertEqual(self.read_data()["u"]["123"]["ids"], ["1", "2"])

    def _push_comic(self):
        return make_comic(
            [
                Chapter(id="1", title="第1话", index=1),
                Chapter(id="2", title="巨乳 第2话", index=2),
            ]
        )

    def _run_push(self, service):
        with mock.patch(
            "astrbot_plugin_manwa.services.subscriptions.asyncio.sleep",
            new=mock.AsyncMock(),
        ):
            asyncio.run(service.check_once())

    def test_push_renders_image_when_output_image_enabled(self):
        """图片模式下订阅推送也走消息层：多行推送转图，图片保留原文。"""
        self.path.write_text(
            json.dumps({"u": {"123": {"title": "测试漫画", "ids": ["1"]}}}),
            encoding="utf-8",
        )
        renderer = _RecordingRenderer()
        messaging = MessagingService(
            SimpleNamespace(
                output_image=True,
                output_image_font="",
                sensitive_filter=True,
                convert_title=True,
            ),
            _MaskingText(),
            renderer,
        )
        service = self.service(FakeCatalog(self._push_comic()), messaging=messaging)

        self._run_push(service)

        self.assertEqual(len(self.context.sent), 1)
        chain = self.context.sent[0][1].chain
        self.assertTrue(any(isinstance(c, Comp.Image) for c in chain))
        self.assertIn("巨乳", renderer.calls[0])

    def test_push_falls_back_to_masked_text_without_renderer(self):
        """渲染失败时推送回退文本，且文本出口仍做敏感词替换。"""
        self.path.write_text(
            json.dumps({"u": {"123": {"title": "测试漫画", "ids": ["1"]}}}),
            encoding="utf-8",
        )
        messaging = MessagingService(
            SimpleNamespace(
                output_image=True,
                output_image_font="",
                sensitive_filter=True,
                convert_title=True,
            ),
            _MaskingText(),
            _RecordingRenderer(result=None),
        )
        service = self.service(FakeCatalog(self._push_comic()), messaging=messaging)

        self._run_push(service)

        chain = self.context.sent[0][1].chain
        self.assertIsInstance(chain[0], Comp.Plain)
        self.assertIn("juru", chain[0].text)
        self.assertNotIn("巨乳", chain[0].text)


class FakeAccess:
    @staticmethod
    def check_permission(_event):
        return True

    @staticmethod
    def permission_denied_text(_event):
        return "denied"


class FakeMessaging:
    plain = staticmethod(lambda event, text: text)


class FakeSubscriptions:
    def __init__(self):
        self.added = []
        self.removed = []

    @staticmethod
    def list_text(_umo):
        return "list"

    @staticmethod
    def error_text(exc):
        return f"友好错误：{exc}"

    async def add(self, umo, raw):
        if raw == "999":
            raise RuntimeError("测试异常")
        self.added.append((umo, raw))
        return "added"

    async def remove(self, umo, raw):
        self.removed.append((umo, raw))
        return "removed"


class FakeEvent:
    unified_msg_origin = "test:FriendMessage:1"

    def __init__(self, message):
        self.message_str = message


class SubscribeHandlerTest(unittest.TestCase):
    def run_handler(self, handler, message):
        event = FakeEvent(message)

        async def collect():
            return [item async for item in handler.subscribe(event)]

        return asyncio.run(collect())

    def test_extra_add_argument_is_rejected(self):
        subs = FakeSubscriptions()
        handler = SubscribeHandler(FakeAccess(), subs, FakeMessaging())

        messages = self.run_handler(handler, "/mwsub 123 extra")

        self.assertIn("用法：", messages[0])
        self.assertEqual(subs.added, [])

    def test_extra_delete_argument_is_rejected(self):
        subs = FakeSubscriptions()
        handler = SubscribeHandler(FakeAccess(), subs, FakeMessaging())

        messages = self.run_handler(handler, "/mwsub del 123 extra")

        self.assertIn("用法：/mwsub del", messages[0])
        self.assertEqual(subs.removed, [])

    def test_reverse_delete_order_is_supported(self):
        subs = FakeSubscriptions()
        handler = SubscribeHandler(FakeAccess(), subs, FakeMessaging())

        messages = self.run_handler(handler, "/mwsub 123 del")

        self.assertEqual(messages, ["removed"])
        self.assertEqual(subs.removed, [("test:FriendMessage:1", "123")])

    def test_add_exception_uses_friendly_formatter(self):
        subs = FakeSubscriptions()
        handler = SubscribeHandler(FakeAccess(), subs, FakeMessaging())

        messages = self.run_handler(handler, "/mwsub 999")

        self.assertEqual(len(messages), 2)
        self.assertIn("正在读取", messages[0])
        self.assertIn("友好错误", messages[1])


if __name__ == "__main__":
    unittest.main()
