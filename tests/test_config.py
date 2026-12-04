import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.core.config import PluginSettings  # noqa: E402


def make_settings(config=None):
    # 走 data/plugins/<plugin> 结构，data_dir 会算到 data/plugin_data 下（不落盘）
    plugin_dir = Path("C:/fake/astrbot/data/plugins/astrbot_plugin_manwa")
    return PluginSettings.from_config(config or {}, plugin_dir)


class ConfigTest(unittest.TestCase):
    def test_defaults(self):
        settings = make_settings()
        self.assertEqual(settings.pdf_page_limit, 100)
        self.assertEqual(settings.zip_group_size, 5)
        self.assertEqual(settings.zip_page_limit, 200)
        self.assertEqual(settings.domains[0], "manwarp.cc")
        self.assertTrue(settings.sensitive_filter)

    def test_domains_dedupe_and_extra(self):
        settings = make_settings({"domain": "https://manwaup.cc/", "extra_domains": "manwaun.cc"})
        self.assertEqual(settings.domains[:2], ["manwaup.cc", "manwaun.cc"])
        self.assertEqual(len(settings.domains), len(set(settings.domains)))

    def test_builtin_domains_have_no_dead_hosts(self):
        settings = make_settings()
        for dead in ("manwarv.cc", "manwart.cc", "manwaro.cc"):
            self.assertNotIn(dead, settings.domains)

    def test_page_and_domain_refresh_defaults(self):
        settings = make_settings()
        self.assertEqual(settings.page_prefetch_pages, 2)
        self.assertEqual(settings.domain_refresh_hours, 24)
        self.assertEqual(make_settings({"domain_refresh_hours": 999}).domain_refresh_hours, 168)
        self.assertEqual(make_settings({"page_prefetch_pages": -1}).page_prefetch_pages, 0)

    def test_numeric_clamps(self):
        settings = make_settings({"per_page": 100, "pdf_page_limit": 1, "zip_page_limit": 9999})
        self.assertEqual(settings.per_page, 20)
        self.assertEqual(settings.pdf_page_limit, 10)
        self.assertEqual(settings.zip_page_limit, 500)

    def test_list_page_limit_clamps(self):
        self.assertEqual(make_settings().list_page_limit, 0)
        self.assertEqual(make_settings({"list_page_limit": 99}).list_page_limit, 50)
        self.assertEqual(make_settings({"list_page_limit": -3}).list_page_limit, 0)

    def test_custom_sensitive_map(self):
        settings = make_settings({"custom_sensitive": "巨乳=juru\n重口=zhongkou\n坏行=bad=extra"})
        self.assertEqual(settings.custom_sensitive_map["巨乳"], "juru")
        self.assertEqual(settings.custom_sensitive_map["重口"], "zhongkou")
        self.assertEqual(settings.custom_sensitive_map["坏行"], "bad=extra")

    def test_hints(self):
        settings = make_settings({"pdf_page_limit": 80, "zip_group_size": 4, "zip_page_limit": 150})
        self.assertEqual(settings.pdf_page_hint(), "每册最多 80 页")
        self.assertEqual(settings.zip_page_hint(), "每册最多 4 话 / 150 页")


if __name__ == "__main__":
    unittest.main()
