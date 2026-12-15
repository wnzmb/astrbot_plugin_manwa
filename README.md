# astrbot_plugin_manwa

漫蛙（`manwarp.cc`）漫画下载插件，命令前缀 `mw`，结构对齐 [`astrbot_plugin_jmcomic`](https://github.com/wnzmb/astrbot_plugin_jmcomic)。

第一轮范围 = [`docs/站点与实现对照.md`](docs/站点与实现对照.md) 里标 ✅ 的 19 项（浏览检索 11、下载 PDF/ZIP 2、运行支撑 6）；🟡/❌ 未实现。

## 安装

1. 把整个目录放进 AstrBot 的 `data/plugins/`。
2. 安装依赖：`pip install -r requirements.txt`
   - `pycryptodome` 是**必需**的：站内正文图是 AES-128-CBC 加密的 webp，不解密会报 `cannot identify image file`。
3. 重载插件，配置项在面板里改，全部有默认值。

## 配置要点

| 配置 | 默认 | 说明 |
|---|---|---|
| `domain` | 空（内置 `manwarp.cc`） | 可填多个，英文逗号分隔；换域名前先跑 `/mwdomain`（会顺带抓官方发布页里的当前域名池） |
| `storage_dir` | 空 | 留空=插件数据目录；可填绝对路径 |
| `use_proxy` / `proxy_url` | 关 | 支持 http / socks5（socks 需 `aiohttp-socks`） |
| `photo_threads` / `image_threads` | 2 / 5 | 话并发 / 单话图片并发；调高更快，但更容易被站点限流 |
| `pdf_page_limit` | 100 | 超过自动分册 |
| `per_page` | 10 | 话列表/下载历史每页条数（5–20） |
| `list_page_limit` | 0 | 搜索结果每条消息最多显示几条；0=不截断（站点一页给多少显示多少），上限 50 |
| `page_prefetch_pages` | 2 | 话页数后台预取几页（每页 10 话）；0=不预取 |
| `domain_refresh_hours` | 24 | 域名池自动刷新间隔；启动时也会检查一次，0=关闭 |
| `zip_group_size` / `zip_page_limit` | 5 / 200 | ZIP 合并规则 |
| `daily_file_limit` / `hourly_file_limit` | 0 | 0=不限 |
| `subscribe_interval` | 3600 | 0=关闭订阅检查 |
| `sensitive_filter` | 开 | 标题/标签/提示里的敏感词替换成拼音，降低平台违规概率 |
| `output_image` | 关 | 多行结果渲染成 PNG 发送（搜索/详情/话列表/排行榜/历史/订阅）；**图片内保留原文**，错误/用法/进度/下载回执/空态保持文本（文本才做敏感词替换） |
| `output_image_font` | 空 | 转图字体路径；留空自动找微软雅黑 / Noto CJK / 文泉驿，找不到回退文本 |
| `custom_sensitive` | 空 | 多行文本框，每行 `敏感词=拼音`（如 `示例=shili`），和 jmcomic 一致；内置还会把 `.乳` / `.交` 两字词（如 `巨乳`→`juru`）转拼音，这里用于补充其他词 |
| `send_cover` | 开 | 详情默认发封面；关后所有详情不发，单次仍可用 `-pic` 关闭 |
| `convert_title` | 开 | 标题繁转简；屏蔽前先繁转简，与 jmcomic 顺序一致 |
| `convert_tags` / `convert_author` | 开 / 开 | 标签 / 作者繁转简 |

## 命令

| 命令 | 作用 |
|---|---|
| `/mws <关键词> [页码]` | 全站搜索（纯数字先当书号，查无直接报错） |
| `/mwt <标签> [页码]` | 标签浏览 |
| `/mwcat [标签] [页码] [-gender X -area X -end X -sort X]` | 分类浏览，取值见下方表 |
| `/mwv <漫画ID> [-author\|-tag\|-pic]` | 详情；默认发封面 PDF（受 `send_cover` 控制），`-pic` 单次不发；`-author`/`-tag` 隐藏作者/标签 |
| `/mwlist <漫画ID> [页码]` | 话列表，版式/错误文案/QQ 违规兜底对齐 `jmlist`；当前页带每话页数 |
| `/mwrank [hot\|new\|end] [页码]` | 排行榜：人气 / 新番 / 完结，10 条一页 |
| `/mw <漫画ID\|章节ID> [-c 话] [-latest N]` | 下载 PDF |
| `/mwzip <漫画ID\|章节ID> [-c 话] [-latest N]` | 下载 ZIP |
| `/mwnow` / `/mwstop` | 进度 / 停止（管理员可加 `-all`） |
| `/mwnext`、`下一页` | 自动翻页 |
| `/mwrand [标签]` | 随机抽一本 |
| `/mwhis [页码\|clear]` / `/mwhis -all [页码]` | 下载历史；`-all` 管理员查看全部成员 |
| `/mwsub <漫画ID>` / `/mwsub list` / `/mwsub del <漫画ID>` | 订阅更新 |
| `/mwdisk` | 管理员查看下载缓存 / ZIP / 数据目录占用与磁盘剩余 |
| `/mwclean [天数\|all]` | 管理员清理图片缓存；保留 `metadata.json`，二次确认 |
| `/mwwhoami` | 查看发送者 ID 与 AstrBot 管理员身份 |
| `/mwdomain [refresh]` | 域名状态：自动刷新时间 + 每个候选的校验结果；`refresh` 立即重抓 |
| `/mwhelp`、`/mw` | 帮助（两条等价，必选 `<>`、可选 `[]`） |
| `/mwupdate` | 更新日志 |

ID 统一按 `MW<数字>` 展示（如 `[MW552481]`），填命令时只写数字。

`-c` 写法：`1` / `1,3,5` / `1-5` / `5:201-` / `5:201-400` / `1:1-5,1:10-15`。

### 下载行为（对齐 jmcomic）

- 页段只拉 `1..最大结束页` 的连续前缀，下次更大页码只补差额。
- 整话失败按 `download_retry_times` 轮重试；连续两轮失败自动切源站域名；仍有缺图时先发已完成页。
- PDF 整章优先，单章超过 `pdf_page_limit` 才按页切；ZIP 受 `zip_group_size` + `zip_page_limit` 双上限。
- 文件名：单话 `MW5203_P001.pdf`，多话 `MW5203_P001-P003.pdf`，页段 `MW5203_P001_p001-100.pdf`，不连续话 `MW5203_P001,P003.pdf`。
- 产物比源图片新时直接复用；发送前预检日/小时限额，超限会给 `稍后继续：/mw <id> -c ...`。
- 同一批目标里已发送过的页段自动跳过，不重复发文件。
- 多目标可以逐个指定：`/mw 5203 -c 1-2 47471 -c 5:1-10`；逗号组 `/mw 5203,47471 -c 1-2` 共享同一个 `-c`。

完整对照见 [`docs/站点与实现对照.md`](docs/站点与实现对照.md) 的下载链路一节。

### 话页数与排行榜

- 话列表接口不给页数，只能逐话抓 `/chapter/<id>`。`mwv` 补前 10 话、`mwlist` 补当前页，抓过的写进 `metadata.json.chapter_pages`，再次查看直接复用。
- 当前页发完后，后台继续预取 `page_prefetch_pages` 页（默认 2 页 × 10 话）；`0` 关闭。
- `/rank` 一页同时渲染 新番 / 人气 / 完结 三榜，`/mwrank` 一次请求拿全，按 `per_page` 分页。

### mwv 封面缓存

- `mwv` 默认下载封面（受 `send_cover` 控制），原图存到本插件 `downloads/MW{书号}/cover.{后缀}`，由 `/mwclean` 按图片一并清理。
- 发送时转成临时 `MW{书号}_封面.pdf`，发完只删 PDF，保留原图。
- `-pic` 不下载、不保存、不发送封面。

### 域名池

- 内置只保留 `manwarp.cc`；发布页（`fuwbp.cc/mw666`）候选会在启动时和每 `domain_refresh_hours` 小时校验一次，只有能打开漫蛙页面、详情模板可解析的才入池。
- 域名被停放/劫持时会返回 200 的 Google 页面，`ping()` 与 `fetch()` 都会识别并跳过。
- 池子存在 `plugin_data/astrbot_plugin_manwa/domains.json`；全部候选失效时保留旧池。

### `/mwcat` 可选取值

| 参数 | 取值 |
|---|---|
| `-gender` 受众 | 全部 / 一般向 / BL向 / 禁漫 / TL向 / GL向 |
| `-area` 地区 | 全部 / 日漫 / 国漫 / 韩漫 / 台漫 / 其他 / 未分类 |
| `-end` 状态 | 全部 / 连载中 / 完结 |
| `-sort` 排序 | 最新 / 最旧 / 收藏 / 新漫 |

示例：`/mwcat 韩漫 -area 韩漫 -sort 收藏`。选项前缀一个或两个连字符都认。

## 测试

`tests/` 里是离线单元测试（不联网、不用 AstrBot 起服务），和 jmcomic 的 `tests/` 一个风格：`unittest` + 每个文件自己补 `sys.path`。

```powershell
# 在插件仓库根目录
python -m unittest discover -s tests -t . -v
```

- 默认会去 `D:\Program Files\AstrBot\backend\app` 找 `astrbot` 包；装在别处就设环境变量 `ASTRBOT_APP=<AstrBot>/backend/app`。
- 测试会自动切到临时目录跑，不会在仓库里生成 `./data`。
- 覆盖（285 例）：HTML 解析（卡片/详情/话/正文图/三榜）、AES 解密、`-c` 话与页段表达式、逐目标参数解析、敏感词替换与拼音还原（含 `.乳` / `.交` 内置规则）、输出转图判定（多行/单行/前缀/空态/强制转图/图片保留原文/渲染回退/LRU）、帮助文案、`MW<id>` 输出格式、发布页域名解析与域名池校验、话页数缓存与复用、详情页 jmv 版式/总页数/空作者空标签/错误分级、`mwv`/`mwlist` ID 归一化与封面开关、`mws` 页码严格校验/中间提示/清翻页会话/最后一页/敏感词占位/纯数字查无不回落/错误分级、`mwrank` 中间提示/严格页码/重复参数/超页/错误分级/翻页路由、话列表 jmlist 版式与 QQ 违规检测、`chapter_list` 直接发送、翻页 `total_pages`、分册规划与命名、续传表达式、限额状态、缓存完整性、配置默认值与钳制、审计修复回归（链接越界/半成品复用/原子限额/封面归属/路径与域名规范化）。
- 端到端（真站点 + ChatUI）仍按 `docs/测试流程.md` 手工跑。

## 数据目录

```
data/plugin_data/astrbot_plugin_manwa/
├── history.json          # 下载历史
├── subscriptions.json    # 订阅（按会话 umo 隔离）
├── domains.json          # 域名池：上次校验时间、可用域名、每个候选的校验结果
├── downloads/MW<书号>/P<话id>_第<序号>话/001.webp
└── zips/
```

## 参考项目

写这个插件前把能找到的 manwa 抓取实现都拉下来读过一遍，下面标明**实际用到了什么**；除 AES 密钥外，所有 CSS/正则选择器、接口行为和边界都在 2026-12-04 对 `manwarp.cc` 重新实测过，没有直接复制上述项目的代码。

| 项目 | 实际参考的内容 |
|---|---|
| [wnzmb/astrbot_plugin_jmcomic](https://github.com/wnzmb/astrbot_plugin_jmcomic) | 整体骨架：`core / services / handlers` 分层、`@register` + `@filter.command` 写法、`event.plain_result/chain_result` 用法、PDF 按页分册与 ZIP 按话数+页数合并、缓存目录命名、翻页会话、限额/历史/订阅的实现思路 |
| [Walter498/manwa-source](https://github.com/Walter498/manwa-source) | **关键**：正文图 AES-128-CBC 解密的 key/iv（`my2ecret782ecret`）。它的目标是 `manwa.me`（国内 DNS 被污染，实测不可用），其余接口未采用 |
| [Hpeter2004/manwa-downloader](https://github.com/Hpeter2004/manwa-downloader) | 镜像域名池与断点续传/重试策略的思路（域名池里绝大多数已失效，最终只保留 `manwarp.cc`） |
| [hp5588/venera-sources](https://github.com/hp5588/venera-sources) | `sources/manwame.js` 的 `/category?format=json` 签名请求思路；目标站不同，未采用 |
| [shixuit/venera-next-manwa-me-source](https://github.com/shixuit/venera-next-manwa-me-source) | `/getBooks` JSON + Cookie 注入方案；目标站不同，未采用 |
| [lvpengxiao/manga-downloader](https://github.com/lvpengxiao/manga-downloader) | `manwaba.com` 的 Playwright 抓取与 `/api/search` 用法，确认了 manwaba 系与 manwarp 是两套后端 |
| [cygy5c9yj4-hash/mccms](https://github.com/cygy5c9yj4-hash/mccms) | 多站聚合里记录的「路径式分页翻不动、只认查询参数」踩坑，直接对应本站 `/booklist/2` 无效、必须 `?page=2` |
| [venera-configs](https://github.com/venera-app/venera-configs) / [wnzmb/venera-configs-wujiajun](https://github.com/wnzmb/venera-configs-wujiajun) | `manwaba.js`（mwuu JSON API 版）与 `manwa.js`（SSR 版）两份源配置，前期摸站点结构和字段的主要依据；实验产物 `manwa.v2.js` 就是这条线 |
| [AstrBot](https://github.com/AstrBotDevs/AstrBot) | 插件框架本身：`Star` / `register` / `filter` / `MessageChain` / `AstrBotConfig` |

依赖库：`aiohttp`、`img2pdf`、`Pillow`、`pycryptodome`、`zhconv`、`aiohttp-socks`。

## 已知限制

- 搜索是站内全文命中，**不能限定字段**（作者名会混入标题含同词的结果）。
- 搜索/分类页没有总数，只有「还有没有下一页」。
- 站点搜索在页码超出可搜索范围时会返回默认列表而不是空页；插件无法仅凭分页控件判断，遇到无关结果请回到第 1 页或换关键词。
- 章节项没有每话页数，要看页数得抓整章。
- 榜单只有新番/人气/完结，没有日/周/月。
- 签到、用户信息、收藏夹、评论：站点需图形验证码登录或数据为空，未实现。

已知限制与「不打算做 / 低优先」的完整清单见 [`docs/版本与缺陷记录.md`](docs/版本与缺陷记录.md) §三 3.2 待办表（T01–T15）。

细节与实测记录见 [`docs/站点与实现对照.md`](docs/站点与实现对照.md)。

## 文档

- [测试流程](docs/测试流程.md)：发布验收清单（自动化回归 + 手工回归 + 测试数据 + 已知环境坑 + BUG 记录模板）
- [版本与缺陷记录](docs/版本与缺陷记录.md)：BUG 索引 + 版本时间线 + 未修待办 + 近期实测原文
- [站点与实现对照](docs/站点与实现对照.md)：站点能力 ✅/🟡/❌、下载链路对照 jmcomic、用户可见差异、实测踩坑
