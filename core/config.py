"""配置解析：把 AstrBot 配置字典变成只读快照，并统一路径。"""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_DOMAIN = "manwarp.cc"
# 只保留实测可用的内置域名。manwarv.cc / manwart.cc / manwaro.cc 三个 2026-12 实测
# TLS 直接失败，留着只会白白多等两轮超时；发布页抓到的候选由 DomainService 校验后
# 动态追加，不再硬编码进代码。
BUILTIN_DOMAINS = ["manwarp.cc"]

# 书库筛选参数取值（实测生效）
GENDER_OPTIONS = {
    "全部": "-1",
    "一般向": "2",
    "BL向": "0",
    "禁漫": "1",
    "TL向": "3",
    "GL向": "4",
}
AREA_OPTIONS = {
    "全部": "",
    "日漫": "3",
    "国漫": "4",
    "韩漫": "2",
    "台漫": "5",
    "其他": "6",
    "未分类": "1",
}
END_OPTIONS = {"全部": "", "连载中": "2", "完结": "1"}
SORT_OPTIONS = {"最新": "-1", "最旧": "0", "收藏": "1", "新漫": "2"}


def _parse_sensitive_map(raw) -> dict[str, str]:
    """每行一条 `敏感词=拼音`（和 jmcomic 相同）；也兼容英文逗号分隔。"""
    result: dict[str, str] = {}
    text = str(raw or "").replace("\r\n", "\n").replace("\r", "\n")
    for line in text.replace(",", "\n").replace("，", "\n").split("\n"):
        line = line.strip()
        if not line or "=" not in line:
            continue
        word, value = line.split("=", 1)
        word = word.strip()
        value = value.strip()
        if word and value:
            result[word] = value
    return result


def _valid_ip(host: str) -> str:
    """严格校验 IP 字面量；带 zone id（`%eth0`）的地址不用于站点域名。"""
    if not host or "%" in host:
        return ""
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return ""


def normalize_host(value) -> str:
    """把域名配置规范成纯主机名：去 scheme/路径/端口/userinfo/尾点。

    站点只按 https 默认端口访问，端口不参与建模；`manwarp.cc:8080`、
    `https://user:pass@manwarp.cc/x` 这类误填统一收敛到 `manwarp.cc`。
    IPv6 支持裸地址与 `[addr]:port` 两种写法，但拒绝 zone id。
    """
    text = str(value or "").strip()
    if not text:
        return ""

    # 裸 IPv6 / 方括号 IPv6：不能直接交给 urlsplit，否则会被当成 host:port 截断。
    if "://" not in text and (text.startswith("[") or text.count(":") >= 2):
        if text.startswith("["):
            end = text.find("]")
            if end < 0:
                return ""
            rest = text[end + 1:]
            if rest and not rest.startswith(":"):
                return ""
            return _valid_ip(text[1:end])
        return _valid_ip(text)

    candidate = text if "://" in text else "//" + text
    try:
        host = urlsplit(candidate).hostname or ""
    except ValueError:
        return ""
    host = host.strip().lower().strip(".")
    if not host or "/" in host or "@" in host:
        return ""
    if ":" in host:
        return _valid_ip(host)
    try:
        ascii_host = host.encode("idna").decode("ascii")
    except UnicodeError:
        return ""
    if not re.fullmatch(r"[a-z0-9.-]+", ascii_host):
        return ""
    if re.fullmatch(r"\d+(\.\d+){3}", ascii_host) and not _valid_ip(ascii_host):
        # 拒绝 `010.1.1.1` 这类前导零 IPv4，避免不同栈按八进制解释。
        return ""
    return ascii_host


def _split(value) -> list[str]:
    if not value:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [item.strip() for item in str(value).replace("，", ",").split(",") if item.strip()]


@dataclass
class PluginSettings:
    plugin_dir: Path
    data_dir: Path
    download_dir: Path
    zip_dir: Path

    domain: str = ""
    # 兼容旧配置：schema 已移除 extra_domains，已有用户配置仍能继续生效。
    extra_domains: list[str] = field(default_factory=list)

    storage_dir: str = ""
    request_timeout: int = 15
    client_retry_times: int = 5
    download_retry_times: int = 3
    download_retry_interval: float = 3.0
    photo_threads: int = 2
    image_threads: int = 5

    per_page: int = 10
    list_page_limit: int = 0
    page_prefetch_pages: int = 2
    domain_refresh_hours: int = 24
    pdf_page_limit: int = 100
    zip_group_size: int = 5
    zip_page_limit: int = 200
    include_info_page: bool = True
    send_interval: float = 5.0

    allow_group: bool = True
    enabled_groups: set[str] = field(default_factory=set)
    use_proxy: bool = False
    proxy_url: str = ""

    page_turn_timeout: int = 60
    page_turn_keyword_enabled: bool = True
    history_max: int = 200

    subscribe_interval: int = 3600
    subscription_push_limit: int = 10

    daily_file_limit: int = 0
    hourly_file_limit: int = 0
    max_batch_targets: int = 0

    convert_title: bool = True
    convert_tags: bool = True
    convert_author: bool = True
    send_cover: bool = True
    sensitive_filter: bool = True
    custom_sensitive: str = ""
    custom_sensitive_map: dict = field(default_factory=dict)
    numeric_search_as_album: bool = True
    jpeg_quality: int = 88
    # 输出转图：默认关闭，只有多行内容才转；字体留空自动探测
    output_image: bool = False
    output_image_font: str = ""

    @property
    def custom_domains(self) -> list[str]:
        """只返回用户显式配置的域名（不含内置兜底），用于 /mwdomain 展示。"""
        result: list[str] = []
        for item in [*_split(self.domain), *self.extra_domains]:
            host = normalize_host(item)
            if host and host not in result:
                result.append(host)
        return result

    @property
    def domains(self) -> list[str]:
        """配置优先，内置域名兜底，去重保序；domain 本身支持逗号分隔多个。"""
        result: list[str] = []
        for item in [*self.custom_domains, *BUILTIN_DOMAINS]:
            host = normalize_host(item)
            if host and host not in result:
                result.append(host)
        return result

    @property
    def base_url(self) -> str:
        primary = self.domains[0] if self.domains else DEFAULT_DOMAIN
        return f"https://{primary}"

    def prepare_directories(self) -> None:
        for path in (self.data_dir, self.download_dir, self.zip_dir):
            path.mkdir(parents=True, exist_ok=True)

    def pdf_page_hint(self) -> str:
        return f"每册最多 {self.pdf_page_limit} 页"

    def zip_page_hint(self) -> str:
        return f"每册最多 {self.zip_group_size} 话 / {self.zip_page_limit} 页"

    @classmethod
    def from_config(cls, config, plugin_dir) -> "PluginSettings":
        config = config or {}
        plugin_dir = Path(plugin_dir)
        # data/plugins/<plugin> -> data/plugin_data/<plugin>
        data_dir = (plugin_dir.parent.parent / "plugin_data" / "astrbot_plugin_manwa").resolve()

        storage_raw = str(config.get("storage_dir", "") or "").strip()
        if storage_raw:
            storage_root = Path(os.path.expanduser(storage_raw))
            if not storage_root.is_absolute():
                # 相对路径必须落在插件数据目录内；`..` 逃逸时回退默认目录。
                candidate = (data_dir / storage_root).resolve()
                data_root = data_dir
                try:
                    candidate.relative_to(data_root)
                except ValueError:
                    candidate = data_root
                storage_root = candidate
        else:
            storage_root = data_dir

        def as_int(key, default):
            try:
                return int(config.get(key, default))
            except (TypeError, ValueError):
                return default

        def as_bool(key, default):
            value = config.get(key, default)
            if isinstance(value, bool):
                return value
            return str(value).lower() in ("1", "true", "yes", "on")

        def as_float(key, default):
            try:
                return float(config.get(key, default))
            except (TypeError, ValueError):
                return default

        settings = cls(
            plugin_dir=plugin_dir,
            data_dir=data_dir,
            download_dir=storage_root / "downloads",
            zip_dir=storage_root / "zips",
            domain=str(config.get("domain", "") or ""),
            extra_domains=_split(config.get("extra_domains", "")),
            storage_dir=storage_raw,
            request_timeout=min(60, max(5, as_int("request_timeout", 15))),
            client_retry_times=min(10, max(1, as_int("client_retry_times", 5))),
            download_retry_times=min(10, max(1, as_int("download_retry_times", 3))),
            download_retry_interval=min(
                30.0, max(0.0, as_float("download_retry_interval", 3.0))
            ),
            photo_threads=min(16, max(1, as_int("photo_threads", 2))),
            image_threads=min(
                32,
                max(
                    1,
                    as_int(
                        "image_threads",
                        as_int("download_concurrency", 5),
                    ),
                ),
            ),
            per_page=min(20, max(5, as_int("per_page", 10))),
            list_page_limit=max(0, min(50, as_int("list_page_limit", 0))),
            page_prefetch_pages=min(5, max(0, as_int("page_prefetch_pages", 2))),
            domain_refresh_hours=min(168, max(0, as_int("domain_refresh_hours", 24))),
            pdf_page_limit=min(500, max(1, as_int("pdf_page_limit", 100))),
            zip_group_size=min(50, max(1, as_int("zip_group_size", 5))),
            zip_page_limit=min(500, max(0, as_int("zip_page_limit", 200))),
            include_info_page=as_bool("include_info_page", True),
            send_interval=min(10.0, max(0.0, as_float("send_interval", 5.0))),
            allow_group=as_bool("allow_group", True),
            enabled_groups=set(_split(config.get("enabled_groups", ""))),
            use_proxy=as_bool("use_proxy", False),
            proxy_url=str(config.get("proxy_url", "") or ""),
            page_turn_timeout=min(600, max(0, as_int("page_turn_timeout", 60))),
            page_turn_keyword_enabled=as_bool("page_turn_keyword_enabled", True),
            history_max=min(10000, max(0, as_int("history_max", 200))),
            subscribe_interval=min(86400, max(0, as_int("subscribe_interval", 3600))),
            subscription_push_limit=min(30, max(1, as_int("subscription_push_limit", 10))),
            daily_file_limit=min(500, max(0, as_int("daily_file_limit", 0))),
            hourly_file_limit=min(200, max(0, as_int("hourly_file_limit", 0))),
            max_batch_targets=min(50, max(0, as_int("max_batch_targets", 0))),
            convert_title=as_bool("convert_title", True),
            convert_tags=as_bool("convert_tags", True),
            convert_author=as_bool("convert_author", True),
            send_cover=as_bool("send_cover", True),
            sensitive_filter=as_bool("sensitive_filter", True),
            custom_sensitive=str(config.get("custom_sensitive", "") or ""),
            custom_sensitive_map=_parse_sensitive_map(config.get("custom_sensitive", "")),
            numeric_search_as_album=as_bool("numeric_search_as_album", True),
            jpeg_quality=min(95, max(60, as_int("jpeg_quality", 88))),
            output_image=as_bool("output_image", False),
            output_image_font=str(config.get("output_image_font", "") or "").strip(),
        )
        return settings
