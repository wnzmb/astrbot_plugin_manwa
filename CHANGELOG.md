# 更新日志

## v0.1.4（2026-12-04）

- 详情命令改为 `/mwv`（对齐 jmcomic 的 `jmv`），`/mwd` 保留为别名。
- 帮助重写：必选参数 `< >`、可选参数 `[ ]`，分「搜索 / 详情 / 下载 / 订阅 / 其他」五段；`/mw`、`/mw help`、`/mwhelp` 都输出完整帮助。
- 所有 ID 统一显示为 `MW<数字>`：详情 `🆔 MW552481`、话列表 `第11话 [MW31530683] …`、搜索结果 `1. [MW5203] …`、历史与订阅、下载提示、打包信息页同步改。
- `/mwdomain` 新增发布页抓取：读 `fuwbp.cc/mw666`（域名池 base64 藏在 `atob()` 里），兜底读走失页 `mwmissing1.cc`，再和配置域名一起做连通性检测并给出建议改动。

## v0.1.3（2026-12-04）

端到端实测后修的三处：

- `/mwsub <书号> del` 词序写反时不再变成重复订阅，会正常取消；`/mwsub del` 缺书号时给出用法提示。
- 只用章节号下载（如 `/mw 31530507`）时，书名改为回查 `/book/{id}`；回查失败也会去掉 `<title>` 里的「-在线阅读-漫蛙漫画」后缀和话名。
- `/mwstop` 只回一条「当前下载已停止」，不再出现「已请求停止 N 个任务」的重复消息。
- 只用章节号下载时，话序不再固定成 `P001`（改为从页面标题解析，如第 11 话就是 `P011`），缓存目录也同步为 `第11话`。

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
