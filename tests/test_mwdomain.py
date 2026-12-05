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
    def __init__(self, message):
        self.message_str = message


class FakeAccess:
    @staticmethod
    def check_permission(_event):
        return True

    @staticmethod
    def permission_denied_text(_event):
        return "denied"

    @staticmethod
    def is_admin(_event):
        return True


class FakeMessaging:
    @staticmethod
    def plain(_event, text):
        return text


class FakeDomains:
    def __init__(self, fail_status=False):
        self.hosts = ["manwarp.cc"]
        self.states = {"manwarp.cc": "正文正常", "old.cc": "跳转到 Google"}
        self.notes = ["发布页 2 个候选"]
        self.updated_at = "2026-12-05 12:00:00"
        self.fail_status = fail_status
        self.refreshed = None

    def status_lines(self):
        if self.fail_status:
            raise RuntimeError("boom")
        return ["🕒 自动更新：每 24 小时；上次 2026-12-05 12:00:00"]

    async def refresh(self, reason="manual"):
        self.refreshed = reason


def make_settings(custom_domains=None):
    return SimpleNamespace(
        domains=["manwarp.cc"],
        custom_domains=list(custom_domains or []),
        domain_refresh_hours=24,
    )


def make_handler(message, custom_domains=None, fail_status=False):
    settings = make_settings(custom_domains)
    domains = FakeDomains(fail_status=fail_status)
    handler = LibraryHandler(
        settings=settings,
        access=FakeAccess(),
        catalog=None,
        client=SimpleNamespace(current_domain="manwarp.cc"),
        messaging=FakeMessaging(),
        pagination=None,
        history=None,
        domains=domains,
    )
    return handler, domains, FakeEvent(message)


def collect(handler, event):
    async def run():
        return [item async for item in handler.domain(event)]

    return asyncio.run(run())


class MwDomainTest(unittest.TestCase):
    def test_default_has_jm_style_prompt_and_custom_line(self):
        handler, _domains, event = make_handler(
            "/mwdomain", custom_domains=["custom.cc", "backup.cc"]
        )

        messages = collect(handler, event)

        self.assertEqual(messages[0], "🌐 正在获取可用域名...")
        self.assertIn("🌐 域名状态", messages[1])
        self.assertIn("⚙️ 你配置的自定义域名：custom.cc, backup.cc", messages[1])

    def test_no_custom_domains_hides_custom_line(self):
        handler, _domains, event = make_handler("/mwdomain")

        messages = collect(handler, event)

        self.assertNotIn("你配置的自定义域名", messages[-1])

    def test_status_error_has_fallback(self):
        handler, _domains, event = make_handler("/mwdomain", fail_status=True)

        messages = collect(handler, event)

        self.assertEqual(messages[0], "🌐 正在获取可用域名...")
        self.assertIn("⚠️ 获取域名状态失败：RuntimeError: boom", messages[-1])

    def test_refresh_keeps_its_own_prompt(self):
        handler, domains, event = make_handler("/mwdomain refresh")

        messages = collect(handler, event)

        self.assertTrue(messages[0].startswith("🔄 正在抓发布页"))
        self.assertFalse(any("正在获取可用域名" in item for item in messages))
        self.assertEqual(domains.refreshed, "manual")


if __name__ == "__main__":
    unittest.main()
