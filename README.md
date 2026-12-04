# astrbot_plugin_manwa

漫蛙（`manwarp.cc`）漫画下载插件，命令前缀 `mw`，结构对齐 [`astrbot_plugin_jmcomic`](https://github.com/wnzmb/astrbot_plugin_jmcomic)。

第一轮范围 = `docs/功能对照-manwa.md` 里标 ✅ 的 23 项；🟡/❌ 未实现。

## 安装

1. 把整个目录放进 AstrBot 的 `data/plugins/`。
2. 安装依赖：`pip install -r requirements.txt`
   - `pycryptodome` 是**必需**的：站内正文图是 AES-128-CBC 加密的 webp，不解密会报 `cannot identify image file`。
3. 重载插件，配置项在面板里改，全部有默认值。

## 配置要点

| 配置 | 默认 | 说明 |
|---|---|---|
| `domain` | `manwarp.cc` | 实测只有这个域名可连；换域名后用 `/mwdomain` 先测 |
| `img_host` | 空 | 图片域名失效时才填，例如 `https://mmwwccffiimmgg15.cc` |
| `storage_dir` | 空 | 留空=插件数据目录；可填绝对路径 |
| `use_proxy` / `proxy_url` | 关 | 支持 http / socks5（socks 需 `aiohttp-socks`） |
| `pdf_page_limit` | 100 | 超过自动分册 |
| `zip_group_size` / `zip_page_limit` | 5 / 200 | ZIP 合并规则 |
| `daily_file_limit` / `hourly_file_limit` | 0 | 0=不限 |
| `subscribe_interval` | 3600 | 0=关闭订阅检查 |
| `custom_sensitive` | 空 | `原词=替换词`，英文逗号分隔 |
| `convert_title` | 开 | 标题繁转简 |

## 命令

| 命令 | 作用 |
|---|---|
| `/mws <关键词> [页码]` | 全站搜索（纯数字先当书号） |
| `/mwt <标签> [页码]` | 标签浏览 |
| `/mwcat [标签] [页码] [--gender X --area X --end X --sort X]` | 分类浏览 |
| `/mwd <书号>` | 详情 |
| `/mwlist <书号> [页码]` | 话列表 |
| `/mw <书号\|章节号> [-c 话] [-latest N]` | 下载 PDF |
| `/mwzip <书号\|章节号> [-c 话] [-latest N]` | 下载 ZIP |
| `/mwnow` / `/mwstop` | 进度 / 停止（管理员可加 `-all`） |
| `/mwnext`、`下一页` | 自动翻页 |
| `/mwrand [标签]` | 随机抽一本 |
| `/mwhis [页码\|clear]` | 下载历史 |
| `/mwsub <书号>` / `/mwsub list` / `/mwsub del <书号>` | 订阅更新 |
| `/mwdomain` | 域名连通性诊断 |
| `/mwhelp` / `/mwupdate` | 帮助 / 更新日志 |

`-c` 写法：`1` / `1,3,5` / `1-5` / `5:201-` / `5:201-400` / `1:1-5,1:10-15`。

## 数据目录

```
data/plugin_data/astrbot_plugin_manwa/
├── history.json          # 下载历史
├── subscriptions.json    # 订阅（按会话 umo 隔离）
├── downloads/MW<书号>/P<话id>_第<序号>话/001.webp
└── zips/
```

## 已知限制

- 搜索是站内全文命中，**不能限定字段**（作者名会混入标题含同词的结果）。
- 搜索/分类页没有总数，只有「还有没有下一页」。
- 章节项没有每话页数，要看页数得抓整章。
- 榜单只有新番/人气/完结，没有日/周/月。
- 签到、用户信息、收藏夹、评论：站点需图形验证码登录或数据为空，未实现。

细节与实测记录见 `docs/功能对照-manwa.md`。
