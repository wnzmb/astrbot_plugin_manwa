# -*- coding: utf-8 -*-
"""第一轮对抗性审计修复的回归用例（临时目录隔离，不碰真实缓存）。"""

import asyncio
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core.config import PluginSettings  # noqa: E402
from astrbot_plugin_manwa.core.models import Chapter, Comic, PageUnit  # noqa: E402
from astrbot_plugin_manwa.handlers.album import AlbumHandler  # noqa: E402
from astrbot_plugin_manwa.handlers.library import LibraryHandler  # noqa: E402
from astrbot_plugin_manwa.handlers.maintenance import MaintenanceHandler  # noqa: E402
from astrbot_plugin_manwa.services.history import HistoryService  # noqa: E402
from astrbot_plugin_manwa.services.maintenance import MaintenanceService  # noqa: E402
from astrbot_plugin_manwa.services.packaging import PackagingService  # noqa: E402
from astrbot_plugin_manwa.services.quota import QuotaService  # noqa: E402


def make_dirs(tmp):
    return SimpleNamespace(
        download_dir=Path(tmp) / "downloads",
        zip_dir=Path(tmp) / "zips",
        data_dir=Path(tmp) / "data",
    )


class FakeEvent:
    unified_msg_origin = "test:FriendMessage:1"

    def __init__(self, message):
        self.message_str = message

    def get_sender_id(self):
        return "42"


class FakeAccess:
    def __init__(self, admin=True):
        self.admin = admin

    def check_permission(self, _event):
        return True

    def permission_denied_text(self, _event):
        return "denied"

    def is_admin(self, _event):
        return self.admin


class FakeMessaging:
    def plain(self, _event, text):
        return text

    def file(self, _event, path, note=""):
        return f"FILE:{Path(path).name}"


class QuotaAtomicTest(unittest.TestCase):
    def test_consume_is_atomic(self):
        tmp = tempfile.mkdtemp(prefix="mw-q-")
        quota = QuotaService(
            SimpleNamespace(
                data_dir=Path(tmp), daily_file_limit=1, hourly_file_limit=0
            )
        )
        self.assertEqual(quota.consume(1), (True, ""))
        ok, reason = quota.consume(1)
        self.assertFalse(ok)
        self.assertIn("每日文件上限", reason)

    def test_release_rolls_back(self):
        tmp = tempfile.mkdtemp(prefix="mw-q-")
        quota = QuotaService(
            SimpleNamespace(
                data_dir=Path(tmp), daily_file_limit=2, hourly_file_limit=0
            )
        )
        quota.consume(2)
        self.assertEqual(quota.file_quota()["day_count"], 2)
        quota.release(1)
        self.assertEqual(quota.file_quota()["day_count"], 1)


class MaintenanceBoundaryTest(unittest.TestCase):
    def test_part_files_are_cleaned(self):
        tmp = tempfile.mkdtemp(prefix="mw-m-")
        settings = make_dirs(tmp)
        folder = settings.download_dir / "MW1" / "P1_第1话"
        folder.mkdir(parents=True)
        old = time.time() - 8 * 86400
        image = folder / "001.webp"
        part = folder / "002.webp.part"
        metadata = settings.download_dir / "MW1" / "metadata.json"
        for path in (image, part):
            path.write_bytes(b"x" * 10)
            os.utime(path, (old, old))
        metadata.write_bytes(b"{}")

        result = MaintenanceService(settings).clean(None, set())

        self.assertEqual(result["files"], 2)
        self.assertFalse(image.exists())
        self.assertFalse(part.exists())
        self.assertTrue(metadata.exists())

    def test_junction_outside_download_dir_is_skipped(self):
        if os.name != "nt":
            self.skipTest("仅 Windows junction")
        tmp = tempfile.mkdtemp(prefix="mw-j-")
        settings = make_dirs(tmp)
        settings.download_dir.mkdir(parents=True)
        outside = Path(tmp) / "outside"
        outside.mkdir()
        secret = outside / "secret.webp"
        secret.write_bytes(b"secret")
        link = settings.download_dir / "MWjunction"
        proc = subprocess.run(
            f'cmd /c mklink /J "{link}" "{outside}"',
            shell=True,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            self.skipTest(f"junction 创建失败：{proc.stderr}")

        result = MaintenanceService(settings).clean(None, set())

        self.assertEqual(result["files"], 0)
        self.assertTrue(secret.exists())


class PackagingBoundaryTest(unittest.TestCase):
    def _one_image(self, tmp):
        from PIL import Image

        path = Path(tmp) / "001.jpg"
        Image.new("RGB", (8, 8), "red").save(path, "JPEG")
        return path

    def test_broken_zip_is_not_reused(self):
        tmp = tempfile.mkdtemp(prefix="mw-p-")
        settings = make_dirs(tmp)
        settings.zip_dir.mkdir(parents=True)
        image = self._one_image(tmp)
        output = settings.zip_dir / "MW1_P001.zip"
        output.write_bytes(b"PK\x03\x04BROKEN")
        old = time.time() - 100
        os.utime(image, (old, old))
        os.utime(output, (time.time(), time.time()))

        packaging = PackagingService(settings, None)
        built = packaging.build_zip(
            [([image], "P1")], output, source_dirs=[tmp], info_text="info"
        )

        self.assertEqual(built, output)
        with zipfile.ZipFile(output) as archive:
            self.assertIn("P1/001.jpg", archive.namelist())

    def test_build_zip_is_atomic_on_failure(self):
        tmp = tempfile.mkdtemp(prefix="mw-p-")
        settings = make_dirs(tmp)
        settings.zip_dir.mkdir(parents=True)
        output = settings.zip_dir / "MW1_P001.zip"
        missing = Path(tmp) / "missing.webp"
        packaging = PackagingService(settings, None)

        with self.assertRaises(Exception):
            packaging.build_zip([([missing], "P1")], output)

        self.assertFalse(output.exists())
        self.assertFalse(any(settings.zip_dir.glob(".MW1_P001.zip.*")))

    def test_broken_pdf_is_regenerated(self):
        tmp = tempfile.mkdtemp(prefix="mw-p-")
        settings = make_dirs(tmp)
        settings.zip_dir.mkdir(parents=True)
        image = self._one_image(tmp)
        output = settings.zip_dir / "MW1_P001.pdf"
        output.write_bytes(b"NOTPDF")
        old = time.time() - 100
        os.utime(image, (old, old))
        os.utime(output, (time.time(), time.time()))
        unit = PageUnit(1, Chapter(id="1", index=1), 1, 1, 1)
        packaging = PackagingService(settings, None)

        built = packaging.build_pdf(
            [(unit, tmp, [image])], output, Comic(id="1"), source_dirs=[tmp]
        )

        self.assertEqual(built, output)
        self.assertTrue(output.read_bytes().startswith(b"%PDF"))

    def test_zip_arc_name_is_sanitized(self):
        unit = PageUnit(1, Chapter(id="../../evil", index=1), 1, 2, 2)
        arc = PackagingService.zip_arc_dir(unit)
        self.assertNotIn("/", arc)
        self.assertNotIn("..", arc)


class ConfigBoundaryTest(unittest.TestCase):
    def test_domains_are_normalized_to_host(self):
        plugin_dir = Path("C:/fake/astrbot/data/plugins/astrbot_plugin_manwa")
        settings = PluginSettings.from_config(
            {"domain": "https://user:pass@manwarp.cc/x,manwarp.cc:8080/"},
            plugin_dir,
        )
        self.assertEqual(settings.domains, ["manwarp.cc"])
        self.assertEqual(settings.base_url, "https://manwarp.cc")

    def test_relative_storage_escape_falls_back_inside_data_dir(self):
        tmp = Path(tempfile.mkdtemp(prefix="mw-c-"))
        plugin_dir = tmp / "data" / "plugins" / "astrbot_plugin_manwa"
        plugin_dir.mkdir(parents=True)
        settings = PluginSettings.from_config(
            {"storage_dir": "../../../escape"}, plugin_dir
        )
        settings.download_dir.relative_to(settings.data_dir)
        for part in settings.download_dir.parts:
            self.assertNotEqual(part, "escape")


class HistoryAndCoverTest(unittest.TestCase):
    def test_corrupt_history_entry_is_reset(self):
        tmp = tempfile.mkdtemp(prefix="mw-h-")
        service = HistoryService(SimpleNamespace(data_dir=Path(tmp), history_max=200))
        service.path.write_text('{"u": "oops"}', encoding="utf-8")

        count = service.add("u", {"id": "1"})

        self.assertEqual(count, 1)
        self.assertEqual(service.list("u"), [{"id": "1"}])

    def test_cover_stays_in_own_download_dir(self):
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (8, 8), "red").save(buf, "JPEG")
        tmp = tempfile.mkdtemp(prefix="mw-cover-")
        settings = make_dirs(tmp)
        settings.data_dir.mkdir(parents=True)
        settings.send_cover = True

        class Client:
            async def download_static(self, _url, dest):
                Path(dest).write_bytes(buf.getvalue())
                return dest

        handler = AlbumHandler(settings, None, None, Client(), FakeMessaging(), None)
        comic = Comic(id="777", title="t", cover="https://x/c.jpg")

        async def run():
            return [m async for m in handler._send_cover(FakeEvent(""), comic)]

        messages = asyncio.run(run())

        self.assertTrue((settings.download_dir / "MW777" / "cover.jpg").exists())
        self.assertFalse(
            (settings.data_dir.parent / "astrbot_plugin_jmcomic").exists()
        )
        self.assertTrue(messages)
        self.assertFalse((settings.data_dir / "MW777_封面.pdf").exists())


class CommandGuardTest(unittest.TestCase):
    def test_non_admin_cannot_refresh_domains(self):
        class Domains:
            def __init__(self):
                self.refreshed = 0
                self.hosts = []
                self.notes = []

            async def refresh(self, _reason):
                self.refreshed += 1

            def status_lines(self):
                return ["x"]

        domains = Domains()
        handler = LibraryHandler(
            SimpleNamespace(domains=["manwarp.cc"], custom_domains=[], per_page=10),
            FakeAccess(admin=False),
            None,
            SimpleNamespace(current_domain="manwarp.cc"),
            FakeMessaging(),
            None,
            None,
            domains,
        )

        async def run():
            return [m async for m in handler.domain(FakeEvent("/mwdomain refresh"))]

        messages = asyncio.run(run())
        self.assertEqual(domains.refreshed, 0)
        self.assertIn("只有管理员", messages[0])

    def test_expired_pending_clean_is_pruned(self):
        class Maintenance:
            human_size = staticmethod(lambda n: f"{n}B")

            def scan_clean(self, _days, _active):
                return {"files": 0, "bytes": 0, "skipped_active": []}

            def clean(self, _days, _active):
                return {"files": 0, "bytes": 0, "failed": 0, "skipped_active": []}

        state = SimpleNamespace(active_downloads={}, pending_cleans={})
        handler = MaintenanceHandler(
            SimpleNamespace(), FakeAccess(admin=True), Maintenance(), state, FakeMessaging()
        )

        async def preview(message):
            return [m async for m in handler.clean(FakeEvent(message))]

        asyncio.run(preview("/mwclean 7"))
        for key in state.pending_cleans:
            state.pending_cleans[key] = time.time() - 1
        asyncio.run(preview("/mwclean 14"))

        self.assertEqual(len(state.pending_cleans), 1)


class TerminateTest(unittest.TestCase):
    def test_terminate_cancels_download_tasks(self):
        from astrbot_plugin_manwa.main import ManwaPlugin

        plugin = ManwaPlugin.__new__(ManwaPlugin)
        holder = {}

        async def scenario():
            async def hang():
                await asyncio.Event().wait()

            task = asyncio.create_task(hang())
            holder["task"] = task
            plugin.state = SimpleNamespace(
                download_tasks={"u": {task}},
                subscribe_task=None,
                domain_task=None,
            )

            async def close():
                return None

            plugin.client = SimpleNamespace(close=close)
            await asyncio.sleep(0)
            await ManwaPlugin.terminate(plugin)
            return task

        async def _run():
            task = await scenario()
            return task

        task = asyncio.run(_run())
        self.assertTrue(task.cancelled() or task.done())
        self.assertEqual(plugin.state.download_tasks, {})


if __name__ == "__main__":
    unittest.main()
