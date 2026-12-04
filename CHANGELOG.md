# 更新日志

## v0.1.2（2026-12-04）

- `custom_sensitive` 对齐 `astrbot_plugin_jmcomic`：多行文本框（`type: text` + `editor_mode`），每行 `敏感词=拼音`，不再用「英文逗号分隔」。
- 新增 `sensitive_filter` 开关（默认开）：开启后标题、标签、提示文案里的敏感词替换成拼音。
- `/mwt`、`/mwrand` 传入列表里显示的拼音时，用 `restore_tag` 还原成站点原词再搜。
- 兼容旧写法：`原词=替换词` 仍然生效，只是替换值建议填拼音。

## v0.1.1（2026-12-04）

修安装失败。

- **requirements 写错版本下限**：`pycryptodome>=10.0.0` 根本不存在（该库只有 3.x/4.x），AstrBot 装依赖时 pip 直接 `error code 1`，插件装不上。改为 `pycryptodome>=3.20.0`。
- 移除未使用的 `reportlab`、`PySocks`、`PyYAML`：`services/packaging.py` 只用 `img2pdf`（失败回退 Pillow），socks 走 `aiohttp_socks` 不需要 PySocks。
- 新增 `aiohttp-socks`，勾了 `use_proxy` + socks5 时不用再手动补依赖。
- 版本号同步到 0.1.1（`metadata.yaml` / `@register` / 帮助与更新日志）。

## v0.1.0（2026-12-04）

首个版本，范围 = `docs/功能对照-manwa.md` 的 ✅ 23 项。

- 搜索 `/mws`、标签 `/mwt`、分类 `/mwcat`（受众/地区/状态/排序 4 维筛选）
- 详情 `/mwd`、话列表 `/mwlist`
- 下载 `/mw`（PDF 按页分册）、`/mwzip`（按话数+页数合并）、`-c` 话/页段、`-latest`、批量书号
- 缓存复用、下载重试、实时进度 `/mwnow`、停止 `/mwstop`、文件限额、发送间隔
- 下载历史 `/mwhis`、订阅推送 `/mwsub`、随机抽漫 `/mwrand`、自动翻页 `/mwnext`
- 群白名单、代理、敏感词替换、标题繁转简、域名诊断 `/mwdomain`
- 正文图 AES-128-CBC 解密（key=iv=`my2ecret782ecret`），依赖 `pycryptodome`

未实现：签到、用户信息、收藏夹/CSV、角色/原作搜索、日周月榜、评论翻页（源侧不可行或数据为空）。
