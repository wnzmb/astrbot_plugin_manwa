import asyncio
import base64
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core.client import ManwaClient, ManwaError  # noqa: E402


def make_settings():
    return SimpleNamespace(
        domain="manwarp.cc",
        domains=["manwarp.cc"],
        extra_domains=[],
        use_proxy=False,
        proxy_url="",
        request_timeout=20,
        img_host="",
    )


def jump_page(domains):
    payload = base64.b64encode(json.dumps(domains).encode()).decode()
    return f"<script>var lks = JSON.parse(atob('{payload}'));</script>"


LOST_PAGE = """
<a href="https://manwa.me" class="btn">永久地址</a>
<a href="https://fuwbp.cc/mw666" class="btn">备用地址</a>
<a href="https://manwaxzbh.cc" class="btnOutline">APP下载</a>
"""


class FakeClient(ManwaClient):
    def __init__(self, settings, jump, lost=None):
        super().__init__(settings)
        self._jump = jump
        self._lost = lost

    async def _fetch_url(self, url: str, timeout: int = 15) -> str:
        if "fuwbp" in url:
            if isinstance(self._jump, Exception):
                raise self._jump
            return self._jump
        if "mwmissing" in url:
            if self._lost is None:
                raise ManwaError("no page")
            return self._lost
        raise ManwaError("unexpected url")


class DomainDiscoveryTest(unittest.TestCase):
    def test_reads_pool_from_jump_page(self):
        client = FakeClient(
            make_settings(),
            jump_page([
                "https://manwaun.cc/",
                "https://manwaup.cc/",
                "https://www.manwaul.cc/",
                "https://manwaun.cc/",
            ]),
        )
        domains, notes = asyncio.run(client.discover_domains())
        self.assertEqual(domains, ["manwaun.cc", "manwaup.cc", "manwaul.cc"])
        self.assertTrue(notes and "4" in notes[0])

    def test_falls_back_to_lost_page(self):
        client = FakeClient(make_settings(), ManwaError("blocked"), LOST_PAGE)
        domains, _ = asyncio.run(client.discover_domains())
        self.assertIn("manwa.me", domains)
        self.assertIn("manwaxzbh.cc", domains)
        # 跳转页本身是发布入口，不该当成漫画站域名推荐
        self.assertNotIn("fuwbp.cc", domains)

    def test_broken_payload_returns_empty(self):
        client = FakeClient(make_settings(), "<script>atob('!!!')</script>", None)
        domains, notes = asyncio.run(client.discover_domains())
        self.assertEqual(domains, [])
        self.assertTrue(any("失败" in note for note in notes))


if __name__ == "__main__":
    unittest.main()
