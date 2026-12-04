"""域名池：发布页发现 + 内容校验 + 每日自动刷新 + 落盘。

为什么不能“发布页给什么就用什么”：2026-12 实测发布页仍在推
manwaun/manwaup/manwaul/manwauo.cc，但这四个域名现在 302 到
www.google.com 并返回 200，正文是 Google 搜索页。只看状态码会把它们当成
可用镜像，之后所有搜索/下载都会对着 Google 解析，表现为“全是空结果”。
所以任何候选域名都必须过 `ManwaClient.ping()` 的内容校验，再进池子。
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta
from pathlib import Path

from astrbot.api import logger


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class DomainService:
    def __init__(self, settings, client):
        self.settings = settings
        self.client = client
        self.path: Path = Path(settings.data_dir) / "domains.json"
        self.hosts: list[str] = []
        self.states: dict[str, str] = {}
        self.updated_at: str = ""
        self.reason: str = ""
        self.last_candidates: list[str] = []
        self.notes: list[str] = []
        self.load()

    # ---------------- 落盘 ----------------
    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        hosts = [str(item) for item in (data.get("hosts") or []) if str(item).strip()]
        self.hosts = hosts
        self.states = {str(k): str(v) for k, v in (data.get("states") or {}).items()}
        self.updated_at = str(data.get("updated_at") or "")
        self.reason = str(data.get("reason") or "")
        if self.hosts:
            self.client.set_dynamic_hosts(self.hosts)
            logger.info(f"域名池已载入 {len(self.hosts)} 个：{self.hosts}")

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "updated_at": self.updated_at,
            "reason": self.reason,
            "hosts": self.hosts,
            "states": self.states,
        }
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.path)

    # ---------------- 刷新 ----------------
    async def refresh(self, reason: str = "manual") -> dict:
        """抓发布页候选 → 逐个内容校验 → 只保留真站点 → 落盘。

        校验全失败时保留上一次的池子（不清空），避免把可用域名一起丢掉。
        """
        notes: list[str] = []
        discovered: list[str] = []
        try:
            discovered, notes = await self.client.discover_domains()
        except Exception as exc:
            notes = [f"发布页读取失败（{type(exc).__name__}）"]

        candidates: list[str] = []
        for host in [*self.settings.domains, *discovered]:
            host = (host or "").strip().lower().strip("/")
            if host and host not in candidates:
                candidates.append(host)
        self.last_candidates = candidates
        self.notes = notes

        states: dict[str, str] = {}
        valid: list[str] = []
        primary = self.settings.domains[0] if self.settings.domains else ""
        for host in candidates:
            ok, detail = await self.client.ping(host, deep=host == primary)
            states[host] = detail
            if ok:
                valid.append(host)

        if valid:
            self.hosts = valid
        self.states = states
        self.updated_at = _now_text()
        self.reason = reason
        self.save()
        self.client.set_dynamic_hosts(self.hosts)

        logger.info(f"域名池刷新完成（{reason}）：可用 {valid or '无（保留旧池）'}，候选 {len(candidates)}")
        return {
            "valid": valid,
            "states": states,
            "candidates": candidates,
            "notes": notes,
            "updated_at": self.updated_at,
        }

    def is_due(self) -> bool:
        hours = int(getattr(self.settings, "domain_refresh_hours", 0) or 0)
        if hours <= 0:
            return False
        if not self.updated_at:
            return True
        try:
            last = datetime.strptime(self.updated_at, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return True
        return datetime.now() - last >= timedelta(hours=hours)

    async def maybe_refresh(self) -> None:
        if not self.is_due():
            return
        try:
            await self.refresh("startup")
        except Exception as exc:
            logger.warning(f"启动时刷新域名池失败：{exc}")

    async def loop(self) -> None:
        """启动即检查一次，之后每 domain_refresh_hours 小时刷新一次。"""
        hours = int(getattr(self.settings, "domain_refresh_hours", 0) or 0)
        if hours <= 0:
            return
        await self.maybe_refresh()
        while True:
            try:
                await asyncio.sleep(max(1, hours) * 3600)
                await self.refresh("daily")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(f"定时刷新域名池失败：{exc}")

    # ---------------- 展示 ----------------
    def status_lines(self) -> list[str]:
        lines: list[str] = []
        hours = int(getattr(self.settings, "domain_refresh_hours", 0) or 0)
        if hours > 0:
            stamp = self.updated_at or "尚未刷新"
            lines.append(f"🕒 自动更新：每 {hours} 小时；上次 {stamp}")
        else:
            lines.append("🕒 自动更新：已关闭（domain_refresh_hours=0）")
        if self.states:
            for host, state in self.states.items():
                mark = "✅" if host in self.hosts else "❌"
                lines.append(f"{mark} {host}  {state}")
        return lines
