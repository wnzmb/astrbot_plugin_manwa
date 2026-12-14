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
        self.assertEqual(settings.custom_domains, [])
        self.assertEqual(settings.request_timeout, 15)
        self.assertEqual(settings.client_retry_times, 5)
        self.assertEqual(settings.download_retry_interval, 3.0)
        self.assertEqual(settings.photo_threads, 2)
        self.assertEqual(settings.image_threads, 5)
        self.assertTrue(settings.sensitive_filter)
        self.assertTrue(settings.send_cover)
        self.assertTrue(settings.convert_tags)
        self.assertTrue(settings.convert_author)

    def test_detail_convert_and_cover_switches(self):
        settings = make_settings(
            {"send_cover": False, "convert_tags": False, "convert_author": False}
        )
        self.assertFalse(settings.send_cover)
        self.assertFalse(settings.convert_tags)
        self.assertFalse(settings.convert_author)

    def test_domains_support_comma_separated_and_dedupe(self):
        settings = make_settings({"domain": "https://manwaup.cc/, manwaun.cc,manwaup.cc"})
        self.assertEqual(settings.domains[:2], ["manwaup.cc", "manwaun.cc"])
        self.assertEqual(settings.custom_domains, ["manwaup.cc", "manwaun.cc"])
        self.assertEqual(len(settings.domains), len(set(settings.domains)))

    def test_legacy_extra_domains_still_work(self):
        settings = make_settings({"domain": "manwaup.cc", "extra_domains": "manwaun.cc"})
        self.assertEqual(settings.domains[:2], ["manwaup.cc", "manwaun.cc"])

    def test_image_threads_and_legacy_concurrency(self):
        self.assertEqual(make_settings({"image_threads": 8}).image_threads, 8)
        self.assertEqual(make_settings({"image_threads": 99}).image_threads, 32)
        self.assertEqual(
            make_settings({"download_concurrency": 7}).image_threads, 7
        )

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
        self.assertEqual(settings.pdf_page_limit, 1)
        self.assertEqual(settings.zip_page_limit, 500)
        self.assertEqual(make_settings({"pdf_page_limit": 0}).pdf_page_limit, 1)

    def test_list_page_limit_clamps(self):
        self.assertEqual(make_settings().list_page_limit, 0)
        self.assertEqual(make_settings({"list_page_limit": 99}).list_page_limit, 50)
        self.assertEqual(make_settings({"list_page_limit": -3}).list_page_limit, 0)

    def test_common_limits_match_schema(self):
        settings = make_settings({
            "request_timeout": 999,
            "client_retry_times": 999,
            "download_retry_times": 999,
            "download_retry_interval": 99,
            "photo_threads": 99,
            "page_prefetch_pages": 99,
            "history_max": 99999,
            "subscription_push_limit": 99,
            "daily_file_limit": 999,
            "hourly_file_limit": 999,
            "max_batch_targets": 99,
        })
        self.assertEqual(settings.request_timeout, 60)
        self.assertEqual(settings.client_retry_times, 10)
        self.assertEqual(settings.download_retry_times, 10)
        self.assertEqual(settings.download_retry_interval, 30.0)
        self.assertEqual(settings.photo_threads, 16)
        self.assertEqual(settings.page_prefetch_pages, 5)
        self.assertEqual(settings.history_max, 10000)
        self.assertEqual(settings.subscription_push_limit, 30)
        self.assertEqual(settings.daily_file_limit, 500)
        self.assertEqual(settings.hourly_file_limit, 200)
        self.assertEqual(settings.max_batch_targets, 50)

    def test_custom_sensitive_map(self):
        settings = make_settings({"custom_sensitive": "巨乳=juru\n重口=zhongkou\n坏行=bad=extra"})
        self.assertEqual(settings.custom_sensitive_map["巨乳"], "juru")
        self.assertEqual(settings.custom_sensitive_map["重口"], "zhongkou")
        self.assertEqual(settings.custom_sensitive_map["坏行"], "bad=extra")

    def test_hints(self):
        settings = make_settings({"pdf_page_limit": 80, "zip_group_size": 4, "zip_page_limit": 150})
        self.assertEqual(settings.pdf_page_hint(), "每册最多 80 页")
        self.assertEqual(settings.zip_page_hint(), "每册最多 4 话 / 150 页")

    def test_output_image_defaults_off(self):
        settings = make_settings()
        self.assertFalse(settings.output_image)
        self.assertEqual(settings.output_image_font, "")

    def test_output_image_reads_config(self):
        settings = make_settings(
            {
                "output_image": True,
                "output_image_font": "  /usr/share/fonts/x.ttc  ",
            }
        )
        self.assertTrue(settings.output_image)
        self.assertEqual(settings.output_image_font, "/usr/share/fonts/x.ttc")

    def test_output_image_bad_type_falls_back_off(self):
        self.assertFalse(make_settings({"output_image": "no"}).output_image)
        self.assertTrue(make_settings({"output_image": "true"}).output_image)


if __name__ == "__main__":
    unittest.main()
