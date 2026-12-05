import asyncio
import os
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

from astrbot_plugin_manwa.handlers.maintenance import MaintenanceHandler  # noqa: E402
from astrbot_plugin_manwa.services.maintenance import MaintenanceService  # noqa: E402


class FakeEvent:
    unified_msg_origin = "test:FriendMessage:1"

    def __init__(self, message):
        self.message_str = message

    @staticmethod
    def get_sender_id():
        return "42"


class FakeAccess:
    def __init__(self, admin=True):
        self.admin = admin

    @staticmethod
    def check_permission(_event):
        return True

    @staticmethod
    def permission_denied_text(_event):
        return "denied"

    def is_admin(self, _event):
        return self.admin


class FakeMessaging:
    @staticmethod
    def plain(_event, text):
        return text


class FakeMaintenance:
    human_size = staticmethod(MaintenanceService.human_size)

    def __init__(self):
        self.scan_calls = []
        self.clean_calls = []

    def disk_report(self):
        report = [
            {
                "label": "下载缓存",
                "albums": 2,
                "images": 10,
                "image_bytes": 1024,
                "metadata": 2,
                "metadata_bytes": 100,
                "files": 12,
                "bytes": 1124,
            },
            {"label": "ZIP 临时", "files": 1, "bytes": 200},
            {"label": "数据目录", "files": 3, "bytes": 300},
        ]
        usage = SimpleNamespace(free=10 * 1024, total=100 * 1024)
        return report, usage

    def scan_clean(self, days, active):
        self.scan_calls.append((days, set(active)))
        return {"files": 2, "bytes": 1024, "skipped_active": ["MW2"]}

    def clean(self, days, active):
        self.clean_calls.append((days, set(active)))
        return {"files": 2, "bytes": 1024, "failed": 0, "skipped_active": ["MW2"]}


def make_handler(message, admin=True, active=None):
    state = SimpleNamespace(
        active_downloads=dict(active or {}),
        pending_cleans={},
    )
    maintenance = FakeMaintenance()
    handler = MaintenanceHandler(
        settings=SimpleNamespace(),
        access=FakeAccess(admin=admin),
        maintenance=maintenance,
        state=state,
        messaging=FakeMessaging(),
    )
    return handler, maintenance, state, FakeEvent(message)


def collect(handler, event, method="clean"):
    async def run():
        return [item async for item in getattr(handler, method)(event)]

    return asyncio.run(run())


class MaintenanceServiceTest(unittest.TestCase):
    def test_disk_report_counts_images_and_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = SimpleNamespace(
                download_dir=root / "downloads",
                zip_dir=root / "zips",
                data_dir=root / "data",
            )
            (settings.download_dir / "MW1" / "P1_第1话").mkdir(parents=True)
            (settings.download_dir / "MW1" / "metadata.json").write_bytes(b"{}")
            (settings.download_dir / "MW1" / "P1_第1话" / "001.webp").write_bytes(b"x" * 10)
            (settings.download_dir / "MW2" / "P2_第2话").mkdir(parents=True)
            (settings.download_dir / "MW2" / "P2_第2话" / "001.jpg").write_bytes(b"y" * 20)
            settings.zip_dir.mkdir(parents=True)
            (settings.zip_dir / "a.zip").write_bytes(b"z" * 5)
            settings.data_dir.mkdir(parents=True)
            (settings.data_dir / "domains.json").write_bytes(b"{}")

            report, _usage = MaintenanceService(settings).disk_report()
            download = report[0]

            self.assertEqual(download["albums"], 2)
            self.assertEqual(download["images"], 2)
            self.assertEqual(download["image_bytes"], 30)
            self.assertEqual(download["metadata"], 1)
            self.assertEqual(download["files"], 3)
            self.assertEqual(report[1]["files"], 1)
            self.assertEqual(report[2]["files"], 1)

    def test_disk_report_data_dir_does_not_double_count_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = SimpleNamespace(
                download_dir=root / "downloads",
                zip_dir=root / "zips",
                data_dir=root,
            )
            (settings.download_dir / "MW1" / "P1_第1话").mkdir(parents=True)
            (settings.download_dir / "MW1" / "P1_第1话" / "001.webp").write_bytes(b"x")
            (root / "domains.json").write_bytes(b"{}")

            report, _usage = MaintenanceService(settings).disk_report()

            self.assertEqual(report[0]["files"], 1)
            self.assertEqual(report[2]["files"], 1)

    def test_scan_and_clean_skip_active_and_keep_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = SimpleNamespace(
                download_dir=root / "downloads",
                zip_dir=root / "zips",
                data_dir=root / "data",
            )
            old = time.time() - 8 * 86400
            mw1 = settings.download_dir / "MW1" / "P1_第1话"
            mw2 = settings.download_dir / "MW2" / "P2_第2话"
            mw1.mkdir(parents=True)
            mw2.mkdir(parents=True)
            image1 = mw1 / "001.webp"
            image2 = mw2 / "001.webp"
            image1.write_bytes(b"x" * 10)
            image2.write_bytes(b"y" * 20)
            os.utime(image1, (old, old))
            os.utime(image2, (old, old))
            metadata = settings.download_dir / "MW1" / "metadata.json"
            metadata.write_bytes(b"{}")

            service = MaintenanceService(settings)
            preview = service.scan_clean(7, {"2"})

            self.assertEqual(preview["files"], 1)
            self.assertEqual(preview["skipped_active"], ["MW2"])

            result = service.clean(7, {"2"})

            self.assertEqual(result["files"], 1)
            self.assertFalse(image1.exists())
            self.assertTrue(image2.exists())
            self.assertTrue(metadata.exists())
            self.assertTrue(mw1.exists())


class MaintenanceHandlerTest(unittest.TestCase):
    def test_clean_requires_second_confirmation(self):
        handler, maintenance, _state, event = make_handler("/mwclean 7")

        first = collect(handler, event)
        self.assertIn("准备清理 7 天前", first[-1])
        self.assertEqual(maintenance.clean_calls, [])

        second = collect(handler, event)
        self.assertIn("已清理 7 天前", second[-1])
        self.assertEqual(maintenance.clean_calls, [(7, set())])

    def test_clean_passes_active_download_ids(self):
        handler, maintenance, _state, event = make_handler(
            "/mwclean all", active={"u": {"book_id": "2"}}
        )

        collect(handler, event)

        self.assertEqual(maintenance.scan_calls, [(None, {"2"})])

    def test_clean_without_arg_does_not_delete(self):
        handler, maintenance, _state, event = make_handler("/mwclean")

        messages = collect(handler, event)

        self.assertIn("用法：/mwclean [天数|all]", messages[-1])
        self.assertEqual(maintenance.scan_calls, [])
        self.assertEqual(maintenance.clean_calls, [])

    def test_disk_requires_admin(self):
        handler, _maintenance, _state, event = make_handler("/mwdisk", admin=False)

        messages = collect(handler, event, method="disk")

        self.assertIn("只有管理员可以使用 /mwdisk", messages[-1])

    def test_disk_output(self):
        handler, _maintenance, _state, event = make_handler("/mwdisk")

        messages = collect(handler, event, method="disk")

        self.assertEqual(messages[0], "💾 正在统计磁盘占用...")
        self.assertIn("下载缓存（2 个漫画目录）", messages[-1])
        self.assertIn("图片：10 个 / 1.0KB", messages[-1])
        self.assertIn("磁盘剩余：10.0KB / 100.0KB", messages[-1])

    def test_whoami_only_distinguishes_admin(self):
        handler, _maintenance, _state, event = make_handler("/mwwhoami", admin=True)
        messages = collect(handler, event, method="whoami")
        self.assertIn("🆔 你的发送者ID：42", messages[-1])
        self.assertIn("👑 AstrBot管理员：是", messages[-1])
        self.assertNotIn("号主", messages[-1])

        handler, _maintenance, _state, event = make_handler("/mwwhoami", admin=False)
        messages = collect(handler, event, method="whoami")
        self.assertIn("👑 AstrBot管理员：否", messages[-1])


if __name__ == "__main__":
    unittest.main()
