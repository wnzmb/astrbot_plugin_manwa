import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.handlers.download import DownloadHandler  # noqa: E402


class FakeEvent:
    message_str = "/mw 123"

    @staticmethod
    def get_sender_id():
        return "1"


class FakeState:
    def __init__(self):
        self.download_tasks = {}


class FakeProgress:
    def __init__(self):
        self.cleared = False

    def set_active(self, user_id, task):
        return None

    def clear(self, user_id, task=None):
        self.cleared = True


class FakeMessaging:
    plain = staticmethod(lambda event, text: text)
    message_budget = staticmethod(lambda event: None)


class StopCancelTest(unittest.TestCase):
    def test_cancel_emits_stop_message(self):
        handler = DownloadHandler.__new__(DownloadHandler)
        handler.settings = SimpleNamespace(max_batch_targets=0)
        handler.access = SimpleNamespace(check_permission=lambda event: True)
        handler.state = FakeState()
        handler.progress = FakeProgress()
        handler.messaging = FakeMessaging()
        started = asyncio.Event()

        async def hang(*_args, **_kwargs):
            started.set()
            await asyncio.Event().wait()
            yield  # pragma: no cover - 仅让函数成为异步生成器

        handler._download_target = hang
        messages = []

        async def run():
            async for message in handler._run(FakeEvent(), "pdf"):
                messages.append(message)

        async def scenario():
            task = asyncio.create_task(run())
            await asyncio.wait_for(started.wait(), timeout=1)
            task.cancel()
            await task

        asyncio.run(scenario())
        self.assertIn("⏹️ 当前下载已停止", messages)
        self.assertTrue(handler.progress.cleared)


if __name__ == "__main__":
    unittest.main()
