import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

import astrbot.api.message_components as Comp  # noqa: E402

from astrbot_plugin_manwa.services.messaging import (  # noqa: E402
    IMAGE_COMMANDS,
    TEXT_PREFIXES,
    MessagingService,
)


class FakeText:
    def safe_text(self, text, convert=False):
        return str(text).replace("巨乳", "juru")


class FakeRenderer:
    def __init__(self, result=(b"PNG",)):
        self.result = result
        self.calls = []

    def render(self, text):
        self.calls.append(text)
        return list(self.result) if self.result else None


class FakeEvent:
    def __init__(self, command="/mws 巨乳"):
        self.message_str = command

    def plain_result(self, text):
        return ("plain", text)

    def chain_result(self, chain):
        return ("chain", chain)


def make_service(enabled=True, renderer=None, **overrides):
    settings = SimpleNamespace(
        output_image=enabled,
        output_image_font="",
        sensitive_filter=True,
        convert_title=True,
    )
    for key, value in overrides.items():
        setattr(settings, key, value)
    renderer = renderer or FakeRenderer()
    return MessagingService(settings, FakeText(), renderer), renderer


class MessagingImageTest(unittest.TestCase):
    def test_short_single_line_stays_text_and_masks(self):
        service, renderer = make_service()
        result = service.plain(FakeEvent(), "🔍 全站搜索巨乳（第1页）...")

        self.assertEqual(result[0], "plain")
        self.assertIn("juru", result[1])
        self.assertEqual(renderer.calls, [])

    def test_multi_line_search_result_becomes_image_with_masked_text(self):
        service, renderer = make_service()
        text = "📚 搜索：巨乳\n1. [MW1] 巨乳标题\n2. [MW2] 第二本"
        result = service.plain(FakeEvent(), text)

        self.assertEqual(result[0], "chain")
        self.assertEqual(len(result[1]), 1)
        self.assertIsInstance(result[1][0], Comp.Image)
        # 渲染前的文本必须已经过敏感词替换
        self.assertIn("juru", renderer.calls[0])
        self.assertNotIn("巨乳", renderer.calls[0])

    def test_long_single_line_stays_text(self):
        service, renderer = make_service()
        text = "🔍 全站搜索" + "很长的关键词" * 30 + "（第1页）..."
        result = service.plain(FakeEvent(), text)

        self.assertEqual(result[0], "plain")
        self.assertEqual(renderer.calls, [])

    def test_image_mode_disabled_keeps_text(self):
        service, renderer = make_service(enabled=False)
        text = "📚 搜索：巨乳\n1. [MW1] 巨乳标题"
        result = service.plain(FakeEvent(), text)

        self.assertEqual(result[0], "plain")
        self.assertIn("juru", result[1])
        self.assertEqual(renderer.calls, [])

    def test_error_and_usage_prompts_stay_text(self):
        service, renderer = make_service()
        for text in (
            "⚠️ 页码必须是大于 0 的整数\n用法：/mws <关键词> [页码]",
            "❌ 漫画ID必须是数字：abc\n示例：/mwv 552481",
            "ℹ️ 当前会话没有订阅 MW5203",
            "💡 提示：\n第二行内容",
            "用法：/mwhis [页码]\n页码只能填一个",
            "当前没有正在进行的下载\n第二行",
        ):
            result = service.plain(FakeEvent("/mws x"), text)
            self.assertEqual(result[0], "plain", text)
        self.assertEqual(renderer.calls, [])

    def test_chapter_id_hint_stays_text(self):
        service, renderer = make_service()
        text = "❌ MW31530507 看起来是章节ID，不是漫画ID。\n该话所属漫画：MW552481"
        result = service.plain(FakeEvent("/mwv 31530507"), text)

        self.assertEqual(result[0], "plain")
        self.assertEqual(renderer.calls, [])

    def test_download_command_stays_text(self):
        service, renderer = make_service()
        text = "📊 下载完成：成功 2/2 个目标\n发送 2 个文件，总计 1.5MB"
        result = service.plain(FakeEvent("/mw 5203,47471"), text)

        self.assertEqual(result[0], "plain")
        self.assertEqual(renderer.calls, [])

    def test_commands_outside_image_set_stay_text(self):
        service, renderer = make_service()
        text = "🧹 准备清理 7 天前的图片缓存\n预计：869 个图片 / 77.0MB"
        for command in ("/mwclean 7", "/mwdisk", "/mwdomain", "/mwnow", "/mwstop"):
            result = service.plain(FakeEvent(command), text)
            self.assertEqual(result[0], "plain", command)
        self.assertEqual(renderer.calls, [])

    def test_mwsub_add_forces_image(self):
        service, renderer = make_service()
        text = "✅ 已订阅：《爱情魔咒》MW5203\n当前 96 话。后台会每 1 小时检查一次。"
        result = service.plain(FakeEvent("/mwsub 5203"), text)

        self.assertEqual(result[0], "chain")
        self.assertEqual(len(renderer.calls), 1)

    def test_mwsub_del_forces_image(self):
        service, renderer = make_service()
        result = service.plain(FakeEvent("/mwsub del 5203"), "✅ 已取消订阅 MW5203")

        self.assertEqual(result[0], "chain")
        self.assertEqual(len(renderer.calls), 1)

    def test_mwsub_del_alias_words_force_image(self):
        service, renderer = make_service()
        for command in ("/mwsub rm 5203", "/mwsub remove 5203", "/mwsub 取消 5203"):
            result = service.plain(FakeEvent(command), "✅ 已取消订阅 MW5203")
            self.assertEqual(result[0], "chain", command)
        self.assertEqual(len(renderer.calls), 3)

    def test_mwsub_add_usage_stays_text(self):
        service, renderer = make_service()
        text = "用法：\n  /mwsub <书号>        订阅更新\n  /mwsub list          查看当前会话订阅"
        result = service.plain(FakeEvent("/mwsub"), text)

        self.assertEqual(result[0], "plain")
        self.assertEqual(renderer.calls, [])

    def test_mwsub_list_uses_multi_line_rule(self):
        service, renderer = make_service()
        text = "🔔 当前会话订阅（1）：\n  MW5203 爱情魔咒（96话）"
        result = service.plain(FakeEvent("/mwsub list"), text)
        self.assertEqual(result[0], "chain")

    def test_mwsub_missing_subscription_stays_text(self):
        service, renderer = make_service()
        result = service.plain(
            FakeEvent("/mwsub del 5203"), "ℹ️ 当前会话没有订阅 MW5203"
        )

        self.assertEqual(result[0], "plain")
        self.assertEqual(renderer.calls, [])

    def test_mwsub_error_stays_text(self):
        service, renderer = make_service()
        result = service.plain(
            FakeEvent("/mwsub 5203"), "❌ 漫画ID必须是大于 0 的数字：abc"
        )

        self.assertEqual(result[0], "plain")
        self.assertEqual(renderer.calls, [])

    def test_renderer_failure_falls_back_to_text(self):
        service, _renderer = make_service(renderer=FakeRenderer(result=None))
        text = "📚 搜索：巨乳\n1. [MW1] 巨乳标题\n2. [MW2] 第二本"
        result = service.plain(FakeEvent(), text)

        self.assertEqual(result[0], "plain")
        self.assertIn("juru", result[1])

    def test_build_chain_force_text(self):
        service, _renderer = make_service()
        chain = service.build_chain(FakeEvent("/mwlist 5203"), "mwlist", "巨乳\n第二行", force_text=True)

        self.assertEqual(len(chain), 1)
        self.assertIsInstance(chain[0], Comp.Plain)
        self.assertIn("juru", chain[0].text)

    def test_build_chain_can_render_image(self):
        service, renderer = make_service()
        chain = service.build_chain(FakeEvent("/mwlist 5203"), "mwlist", "巨乳\n第二行")

        self.assertEqual(len(chain), 1)
        self.assertIsInstance(chain[0], Comp.Image)
        self.assertIn("juru", renderer.calls[0])

    def test_file_chain_keeps_components(self):
        service, renderer = make_service()
        file_component = Comp.File(file="x.pdf", name="x.pdf")
        result = service.chain(
            FakeEvent("/mw 5203"),
            [Comp.Plain("巨乳"), file_component],
        )

        self.assertEqual(result[0], "chain")
        self.assertIsInstance(result[1][0], Comp.Plain)
        self.assertIn("juru", result[1][0].text)
        self.assertIs(result[1][1], file_component)
        self.assertEqual(renderer.calls, [])

    def test_command_name_strips_slash(self):
        service, _renderer = make_service()
        self.assertEqual(service.command_name(FakeEvent("/mws x")), "mws")
        self.assertEqual(service.command_name(FakeEvent("mws x")), "mws")
        self.assertEqual(service.command_name(FakeEvent("")), "")

    def test_image_commands_set_excludes_write_only_commands(self):
        # 写操作回执默认保持文本，避免把操作指引渲染进图片
        for command in ("mwclean", "mwnow", "mwstop", "mwdomain", "mw", "mwzip"):
            self.assertNotIn(command, IMAGE_COMMANDS)
        self.assertIn("mwsub", IMAGE_COMMANDS)
        # mwhis 是内容型（历史列表），但 `mwhis clear` 单行回执仍按多行规则走文本
        self.assertIn("mwhis", IMAGE_COMMANDS)

    def test_text_prefixes_cover_prompt_kinds(self):
        for prefix in ("⚠️", "❌", "ℹ️", "💡", "📊", "用法："):
            self.assertIn(prefix, TEXT_PREFIXES)


if __name__ == "__main__":
    unittest.main()
