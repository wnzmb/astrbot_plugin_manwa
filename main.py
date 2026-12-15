import asyncio
import os
from pathlib import Path
from typing import Any

from astrbot.api import logger, AstrBotConfig
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register

from .core.client import ManwaClient
from .core.config import PluginSettings
from .core.state import PluginState
from .handlers.album import AlbumHandler
from .handlers.download import DownloadHandler
from .handlers.library import LibraryHandler
from .handlers.maintenance import MaintenanceHandler
from .handlers.navigation import NavigationHandler
from .handlers.search import SearchHandler
from .handlers.subscribe import SubscribeHandler
from .handlers.system import SystemHandler
from .core.version import VERSION
from .services.access import AccessService
from .services.cache import CacheService
from .services.catalog import CatalogService
from .services.domains import DomainService
from .services.download import DownloadService
from .services.history import HistoryService
from .services.maintenance import MaintenanceService
from .services.messaging import MessagingService
from .services.packaging import PackagingService
from .services.pagination import PageSessionService
from .services.progress import ActiveDownloadService
from .services.quota import QuotaService
from .services.subscriptions import SubscriptionService
from .services.text import TextService


@register("astrbot_plugin_manwa", "wnzmb", "漫蛙漫画下载插件（manwarp.cc）", VERSION)
class ManwaPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig | dict[str, Any] | None = None):
        super().__init__(context)
        self.config = config or {}

        self.settings = PluginSettings.from_config(
            self.config, Path(os.path.dirname(__file__))
        )
        self.settings.prepare_directories()
        settings = self.settings

        self.state = PluginState()
        self.client = ManwaClient(settings)
        self.access = AccessService(settings)
        self.pagination = PageSessionService(settings, self.state)
        self.progress = ActiveDownloadService(self.state)
        self.cache = CacheService(settings)
        self.text = TextService(settings)
        self.catalog = CatalogService(settings, self.client, self.text, self.cache)
        self.domains = DomainService(settings, self.client)
        self.messaging = MessagingService(settings, self.text)
        self.quota = QuotaService(settings)
        self.history = HistoryService(settings)
        self.maintenance_service = MaintenanceService(settings)
        self.download = DownloadService(settings, self.client, self.cache)
        self.packaging = PackagingService(settings, self.cache)
        self.subscriptions = SubscriptionService(
            settings,
            self.client,
            self.catalog,
            self.state,
            self.context,
            self.text,
            self.messaging,
        )

        self.search_handler = SearchHandler(
            settings, self.access, self.catalog, self.messaging, self.pagination
        )
        self.album = AlbumHandler(
            settings, self.access, self.catalog, self.client, self.messaging, self.pagination
        )
        self.download_handler = DownloadHandler(
            settings,
            self.access,
            self.client,
            self.catalog,
            self.cache,
            self.download,
            self.packaging,
            self.state,
            self.progress,
            self.messaging,
            self.history,
            self.quota,
        )
        self.library = LibraryHandler(
            settings,
            self.access,
            self.catalog,
            self.client,
            self.messaging,
            self.pagination,
            self.history,
            self.domains,
        )
        self.subscribe_handler = SubscribeHandler(
            self.access, self.subscriptions, self.messaging
        )
        self.system = SystemHandler(settings, self.access, self.client, self.messaging)
        self.maintenance = MaintenanceHandler(
            settings,
            self.access,
            self.maintenance_service,
            self.state,
            self.messaging,
        )
        self.navigation = NavigationHandler(
            self.access,
            self.pagination,
            self.messaging,
            {
                "mw_search": self.search_handler.site,
                "mw_search_tag": self.search_handler.tag,
                "mw_category": self.library.category,
                "mw_ranking": self.library.ranking,
                "mw_chapter_list": self.album.chapter_list,
                "mw_history": self.library.history,
            },
        )

        logger.info(
            f"Manwa 插件初始化完成 v{VERSION}，域名序: {settings.domains}，"
            f"代理: {'已启用' if settings.use_proxy else '直连'}"
        )

    # ========== /mwv（旧名 /mwd）详情 ==========
    @filter.command("mwv", alias={"mwd"})
    async def mw_detail(self, event: AstrMessageEvent):
        """查看漫画详情，用法：/mwv <漫画ID>"""
        async for message in self.album.view(event):
            yield message

    # ========== /mwlist 话列表 ==========
    @filter.command("mwlist")
    async def mw_chapter_list(self, event: AstrMessageEvent):
        """查看话列表，用法：/mwlist <书号> [页码]"""
        async for message in self.album.chapter_list(event):
            yield message

    # ========== /mw 下载 PDF ==========
    @filter.command("mw", alias={"mwphoto"})
    async def mw_download(self, event: AstrMessageEvent):
        """下载漫画/章节并发送 PDF，用法：/mw <书号|章节号> [-c 话] [-latest N]"""
        async for message in self.download_handler.download(event):
            yield message

    # ========== /mwzip 下载 ZIP ==========
    @filter.command("mwzip")
    async def mw_download_zip(self, event: AstrMessageEvent):
        """下载漫画/章节并发送 ZIP"""
        async for message in self.download_handler.download_zip(event):
            yield message

    # ========== /mwstop 停止 ==========
    @filter.command("mwstop")
    async def mw_stop(self, event: AstrMessageEvent):
        """停止当前用户的下载，管理员可加 -all"""
        async for message in self.download_handler.stop(event):
            yield message

    # ========== /mwnow 进度 ==========
    @filter.command("mwnow")
    async def mw_now(self, event: AstrMessageEvent):
        """查看下载进度，管理员可加 -all"""
        async for message in self.download_handler.now(event):
            yield message

    # ========== /mwnext 翻页 ==========
    @filter.command("mwnext")
    async def mw_next(self, event: AstrMessageEvent):
        """翻到最近一次列表的下一页"""
        async for message in self.navigation.next(event):
            yield message

    @filter.regex(r"^(?:下一页|下页)$")
    async def mw_next_keyword(self, event: AstrMessageEvent):
        """有效期内发送「下一页/下页」自动翻页；无会话时静默。"""
        if not self.settings.page_turn_keyword_enabled:
            return
        async for message in self.navigation.next_keyword(event):
            yield message

    # ========== /mws 搜索 ==========
    @filter.command("mws")
    async def mw_search(self, event: AstrMessageEvent):
        """全站搜索，用法：/mws <关键词> [页码]"""
        async for message in self.search_handler.site(event):
            yield message

    # ========== /mwt 标签 ==========
    @filter.command("mwt")
    async def mw_search_tag(self, event: AstrMessageEvent):
        """按标签浏览，用法：/mwt <标签> [页码]"""
        async for message in self.search_handler.tag(event):
            yield message

    # ========== /mwcat 分类 ==========
    @filter.command("mwcat")
    async def mw_category(self, event: AstrMessageEvent):
        """分类浏览，用法：/mwcat [标签] [页码] [-gender X -area X -end X -sort X]"""
        async for message in self.library.category(event):
            yield message

    # ========== /mwrand 随机 ==========
    @filter.command("mwrand")
    async def mw_random(self, event: AstrMessageEvent):
        """随机抽一本，用法：/mwrand [标签]"""
        async for message in self.search_handler.random(event):
            yield message

    # ========== /mwhis 历史 ==========
    @filter.command("mwhis")
    async def mw_history(self, event: AstrMessageEvent):
        """下载历史，用法：/mwhis [页码|clear]"""
        async for message in self.library.history(event):
            yield message

    # ========== /mwsub 订阅 ==========
    @filter.command("mwsub")
    async def mw_subscribe(self, event: AstrMessageEvent):
        """订阅更新，用法：/mwsub <书号> | list | del <书号>"""
        async for message in self.subscribe_handler.subscribe(event):
            yield message

    # ========== /mwrank 排行榜 ==========
    @filter.command("mwrank")
    async def mw_rank(self, event: AstrMessageEvent):
        """排行榜，用法：/mwrank [hot|new|end] [页码]"""
        async for message in self.library.ranking(event):
            yield message

    # ========== /mwdisk 磁盘占用 ==========
    @filter.command("mwdisk")
    async def mw_disk(self, event: AstrMessageEvent):
        """查看缓存磁盘占用"""
        async for message in self.maintenance.disk(event):
            yield message

    # ========== /mwclean 清理缓存 ==========
    @filter.command("mwclean")
    async def mw_clean(self, event: AstrMessageEvent):
        """清理图片缓存，用法：/mwclean [天数|all]"""
        async for message in self.maintenance.clean(event):
            yield message

    # ========== /mwwhoami 身份 ==========
    @filter.command("mwwhoami")
    async def mw_whoami(self, event: AstrMessageEvent):
        """查看自己的发送者 ID 与管理员身份"""
        async for message in self.maintenance.whoami(event):
            yield message

    # ========== /mwdomain 域名诊断 ==========
    @filter.command("mwdomain")
    async def mw_domain(self, event: AstrMessageEvent):
        """查看域名状态；加 refresh 立即刷新"""
        async for message in self.library.domain(event):
            yield message

    # ========== /mwhelp 帮助 ==========
    @filter.command("mwhelp")
    async def mw_help(self, event: AstrMessageEvent):
        """命令帮助"""
        async for message in self.system.help(event):
            yield message

    # ========== /mwupdate 更新日志 ==========
    @filter.command("mwupdate")
    async def mw_changelog(self, event: AstrMessageEvent):
        """更新日志"""
        async for message in self.system.changelog(event):
            yield message

    async def initialize(self):
        """插件激活时启动订阅检查与域名池每日刷新。"""
        if self.settings.domain_refresh_hours > 0 and self.state.domain_task is None:
            self.state.domain_task = asyncio.create_task(self.domains.loop())
            logger.info(
                f"域名池自动刷新已启动，每 {self.settings.domain_refresh_hours} 小时一次"
            )
        if self.settings.subscribe_interval > 0 and self.state.subscribe_task is None:
            self.state.subscribe_task = asyncio.create_task(self.subscriptions.loop())
            logger.info(f"订阅更新检查已启动，间隔 {self.settings.subscribe_interval} 秒")

    async def terminate(self):
        # 先取消在途下载协程，避免重载后残留任务对着已关闭的 aiohttp 会话跑。
        pending: list[asyncio.Task] = []
        for tasks in list(self.state.download_tasks.values()):
            for task in list(tasks):
                try:
                    if task is not None and not task.done():
                        task.cancel()
                        pending.append(task)
                except Exception:
                    continue
        self.state.download_tasks.clear()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

        for name, label in (("subscribe_task", "订阅检查"), ("domain_task", "域名刷新")):
            task = getattr(self.state, name, None)
            setattr(self.state, name, None)
            if task is None:
                continue
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                logger.debug(f"停止{label}任务时出错: {exc}")
        try:
            await self.client.close()
        except Exception:
            pass


