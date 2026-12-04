import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.handlers.library import LibraryHandler  # noqa: E402


class FakeEvent:
    unified_msg_origin = "test:FriendMessage:1"

    def __init__(self, message):
        self.message_str = message

    @staticmethod
    def get_sender_id():
        return "1"


class FakeAccess:
    def __init__(self, admin=False):
        self.admin = admin

    @staticmethod
    def check_permission(_event):
        return True

    def is_admin(self, _event):
        return self.admin

    @staticmethod
    def permission_denied_text(_event):
        return "denied"


class FakeMessaging:
    plain = staticmethod(lambda event, text: text)

    class _Text:
        @staticmethod
        def safe_text(text, convert=False):
            return text

    text = _Text()


class FakePagination:
    def __init__(self):
        self.cleared = 0
        self.remembered = []

    def clear(self, _event):
        self.cleared += 1

    def remember(self, _event, next_command, page, has_next, total_pages=None):
        self.remembered.append((next_command, page, has_next, total_pages))


class FakeHistory:
    def __init__(self, user_items=None, all_items=None):
        self.user_items = user_items or []
        self.all_items = all_items or {}
        self.list_calls = 0
        self.load_calls = 0
        self.clear_calls = 0

    async def list_async(self, _user_id):
        self.list_calls += 1
        return list(self.user_items)

    async def load_async(self):
        self.load_calls += 1
        return dict(self.all_items)

    async def clear_async(self, _user_id):
        self.clear_calls += 1


def make_items(count, start=1):
    return [
        {
            "id": str(start + index),
            "title": f"测试漫画{start + index}",
            "chapters": 3,
            "pages": 30,
            "size_mb": 1.5,
            "time": "2026-12-04 22:00",
        }
        for index in range(count)
    ]


def make_handler(history, admin=False, per_page=2):
    return LibraryHandler(
        settings=SimpleNamespace(
            per_page=per_page,
            convert_title=True,
        ),
        access=FakeAccess(admin=admin),
        catalog=None,
        client=None,
        messaging=FakeMessaging(),
        pagination=FakePagination(),
        history=history,
        domains=None,
    )


def run(handler, event):
    async def collect():
        return [message async for message in handler.history(event)]

    return asyncio.run(collect())


class HistoryTest(unittest.TestCase):
    def test_page_zero_is_rejected_and_session_is_cleared(self):
        history = FakeHistory(user_items=make_items(3))
        handler = make_handler(history)

        messages = run(handler, FakeEvent("/mwhis 0"))

        self.assertIn("页码必须是大于 0 的整数", messages[0])
        self.assertEqual(history.list_calls, 0)
        self.assertEqual(handler.pagination.cleared, 1)

    def test_over_page_warns_instead_of_clamping(self):
        history = FakeHistory(user_items=make_items(3))
        handler = make_handler(history)

        messages = run(handler, FakeEvent("/mwhis 3"))

        self.assertIn("只有 2 页，已到最后一页", messages[0])
        self.assertEqual(handler.pagination.remembered, [])

    def test_middle_page_has_prev_and_next(self):
        history = FakeHistory(user_items=make_items(5))
        handler = make_handler(history)

        messages = run(handler, FakeEvent("/mwhis 2"))

        self.assertIn("📜 下载历史（第2/3页，共5条）：", messages[0])
        self.assertIn("3. [MW3] 测试漫画3  (1.5MB)  2026-12-04 22:00", messages[0])
        self.assertNotIn("话 /", messages[0])
        self.assertIn("上一页：/mwhis 1", messages[0])
        self.assertIn("下一页：/mwhis 3", messages[0])
        self.assertNotIn("（或发「下页」）", messages[0])
        self.assertIn("/mwhis clear 清空历史", messages[0])
        self.assertEqual(
            handler.pagination.remembered,
            [("/mwhis 3", 2, True, 3)],
        )

    def test_last_page_has_prev_and_clear_without_next(self):
        history = FakeHistory(user_items=make_items(5))
        handler = make_handler(history)

        messages = run(handler, FakeEvent("/mwhis 3"))

        self.assertIn("上一页：/mwhis 2", messages[0])
        self.assertNotIn("下一页：/mwhis 4", messages[0])
        self.assertIn("/mwhis clear 清空历史", messages[0])
        self.assertEqual(handler.pagination.remembered, [("", 3, False, 3)])

    def test_plain_history_truncates_title_like_jmhis(self):
        long_title = "测试" + "漫" * 35
        history = FakeHistory(
            user_items=[
                {
                    "id": "9",
                    "title": long_title,
                    "size_mb": 2.0,
                    "time": "2026-12-05 10:00",
                }
            ]
        )
        handler = make_handler(history)

        messages = run(handler, FakeEvent("/mwhis"))

        self.assertIn("1. [MW9] " + long_title[:30] + "  (2.0MB)  2026-12-05 10:00", messages[0])
        self.assertNotIn(long_title, messages[0])

    def test_clear_uses_async_service_and_clears_session(self):
        history = FakeHistory(user_items=make_items(2))
        handler = make_handler(history)

        messages = run(handler, FakeEvent("/mwhis clear"))

        self.assertEqual(messages, ["🧹 你的下载历史已清空"])
        self.assertEqual(history.clear_calls, 1)
        self.assertEqual(handler.pagination.cleared, 1)

    def test_all_groups_users_and_paginates(self):
        history = FakeHistory(
            all_items={
                "1": make_items(11),
                "2": make_items(1, start=100),
            }
        )
        handler = make_handler(history, admin=True)

        messages = run(handler, FakeEvent("/mwhis -all"))

        self.assertIn("全部成员下载历史（2人，共12条，第1/2页）", messages[0])
        self.assertIn("👤 用户 1（共11条，本页10条）", messages[0])
        self.assertIn("👤 用户 2（共1条，本页1条）", messages[0])
        self.assertEqual(
            handler.pagination.remembered,
            [("/mwhis -all 2", 1, True, 2)],
        )

    def test_all_requires_admin(self):
        history = FakeHistory(all_items={"1": make_items(1)})
        handler = make_handler(history, admin=False)

        messages = run(handler, FakeEvent("/mwhis -all"))

        self.assertIn("只有管理员可以使用 /mwhis -all", messages[0])
        self.assertEqual(history.load_calls, 0)


if __name__ == "__main__":
    unittest.main()
