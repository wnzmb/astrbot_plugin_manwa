# 漫蛙（manwa）插件功能对照

> 对照基准：`astrbot_plugin_jmcomic` v0.7.26（下载链路对照 v0.2.0 起，逐目标 `-c` 见 v0.2.1）
> 本插件版本：v0.2.1（2026-12-04）
> 判定依据：对 `manwarp.cc`（SSR 站）的真实请求 + 本地 ChatUI 实机，不是推测。
> 符号说明：✅ 可做且已实现 ｜ 🟡 可做但要降级或额外成本 ｜ ❌ 源侧不可行

## 一、✅ 已具备

### 1.1 浏览与检索

| # | 功能 | JM 插件做法 | manwa 实测 | 本插件实现 |
|---|---|---|---|---|
| 1 | 全站搜索 + 翻页 | `/jms 关键词 [页码]` | `/search?keyword=&page=`，`?page=` 真实生效；每页去重后 24–28 条（站点每页条数浮动） | `/mws` → `services/catalog.py` |
| 2 | 标签搜索 | `/jmt 标签` | `/booklist?tag=xxx`，每页 45 条 | `/mwt` |
| 3 | 分类浏览（4 维筛选） | JM 插件没有 | `/booklist` 支持 标签 + 受众 + 地区 + 状态 + 排序 | `/mwcat`，`services/library` |
| 4 | 详情面板 | `/jmv <id>` | 标题、作者、状态、地区、类别、标签、简介、更新时间、话数 | `/mwv`（`/mwd` 别名） |
| 5 | 话列表 | `/jmlist <id>` | `a[href^='/chapter/']` 全量渲染，53/130 话一次取全 | `/mwlist` |
| 6 | 随机抽漫 | 榜单随机 | 随机标签 + 随机页 | `/mwrand` |
| 7 | 自动翻页 | 会话 + `下一页` | 与源无关 | `/mwnext` / 「下页」 |
| 8 | 域名诊断 | `/jmdomain` | 配置域名 + 官方发布页域名池（`fuwbp.cc/mw666` 的 base64 池） | `/mwdomain` |
| 9 | 订阅更新推送 | 对比 `photo_id` 集合 | 详情页可拿全量章节 id + 更新时间 | `/mwsub` |
| 10 | 下载历史 | JSON 存储 | 与源无关 | `/mwhis` |

### 1.2 下载（v0.2.0 起与 jmcomic 同构）

| # | 功能 | JM 插件做法 | manwa 实现 | 说明 |
|---|---|---|---|---|
| 11 | 整本下载 | `/jm <id>` | `/mw <id>` | 默认全部话 |
| 12 | 单话 / 多话 | `-c 31` / `-c 31-40` | 同 | `-c` 宽容解析，越界项进 invalid 提示 |
| 13 | 页段 / 续传 | `-c 5:201-400`、`-c 5:201-` | 同 | 只下 1..最大结束页 的连续前缀，后续只补差额 |
| 14 | 批量目标 | `id1,id2` 共享参数 | `id1,id2 -c 1-2`；`id1 -c 1 id2 -c 5:1-10` | v0.2.1 起支持逐目标绑定 |
| 15 | 最新 N 话 | `-latest N` | 同 | 可逐目标指定 |
| 16 | 章节 ID 直达 | `p<id>` / 自动探测 | 章节 ID 直接下；`-c 201-400` 按页段 | BUG-008 修复后页段不再退化整话 |
| 17 | PDF 按页分册 | 整章优先，单章超限切页 | 同 | `pdf_page_limit` |
| 18 | ZIP 双上限合并 | 话数 + 页数 | 同 | `zip_group_size` / `zip_page_limit` |
| 19 | 文件命名 | `JM{id}_P031-P035`、`_p031-050`、`P031,P035` | `MW{id}_...` 同规则 | 页段后缀小写 `_p`，不连续话逗号 |
| 20 | PDF 封面 + 元数据 | 系统 CJK 字体封面、title/author 等 | 同 | `services/packaging.py` |
| 21 | 产物复用 | 输出比源新则跳过打包 | 同 | 比对源图片 mtime |
| 22 | 下载重试 / 部分成功 | 多轮重试，有图先发 | 同 | 最少 3 轮，连续两轮失败切域名 |
| 23 | 域名 failover | `failover_domain()` | 同 | `ManwaClient.failover_domain()` |
| 24 | 图片缓存复用 | 逐章完整性判定 | 同 | `metadata.json.chapter_pages` 记服务端页数 |
| 25 | 实时进度 | 页数 done/total、打包阶段 | 同 | `services/progress.py`，`/mwnow` |
| 26 | 停止下载 | task.cancel | 同 | `/mwstop`，管理员 `-all` |
| 27 | 文件限额 | 发送前预检 + 续传提示 | 同 | 超限给 `稍后继续：/mw <id> -c ...` |
| 28 | 本批次页段去重 | `sent_ranges` | 同 | 同一批目标不重复发同一页段 |
| 29 | QQ 消息预算 | 4/5 条，预算不足省略汇总 | 同 | `MessagingService.message_budget` |
| 30 | 收尾汇总 | 成功 x/y、文件数、MB、失败目标、额度 | 同 | — |

> 逐项代码级对照与三处有意差异见 `docs/下载对齐-jmcomic.md`。

### 1.3 运行支撑

| # | 功能 | 说明 |
|---|---|---|
| 31 | 群白名单 | `services/access.py` |
| 32 | 代理（HTTP / SOCKS5） | `core/client.py`，SOCKS 需 `aiohttp-socks` |
| 33 | 敏感词 / 简繁转换 | `services/text.py`，配置与 jmcomic 同款多行 `原词=拼音` |
| 34 | 离线单测 | `tests/`，`unittest`，73 例 |
| 35 | 版本号单一来源 | `core/version.py`，metadata / register / 帮助 / 日志共用 |

## 二、🟡 可做但要降级

| # | 功能 | 差在哪 | 降级方案 |
|---|---|---|---|
| 1 | 作者搜索 `/jma` | `/search` 能命中作者名，但不是字段限定，标题含同词的会混进来 | 并入 `/mws`，不做独立命令 |
| 2 | 搜索总数「共 N 条」 | 搜索页没有 total；分页控件只渲染 2~5 窗口 | 只报「本页 N 条」，翻到空页即结束 |
| 3 | 固定每页条数 | 站点一页条数会浮动（实测 24/28） | 配置 `list_page_limit` 只截断展示，不改站点分页 |
| 4 | 话列表显示页数 | 章节项只有标题，无页数；页数要抓章节页 | 下载时写入 `metadata.json.chapter_pages`，列表不显示 |
| 5 | 6 种排序 | 站点只有 最新 / 最旧 / 收藏 / 新漫 | 保留 4 种，其余给提示 |
| 6 | 图片格式 | 正文图是 AES-128-CBC 加密 webp | 解密后用 Pillow 转 JPEG；ZIP 保留解密原图 |
| 7 | 排行榜 | `/rank` 只有新番/人气/完结 | 后续做 `/mwrank hot/end/new` |
| 8 | 评论 | `/commentmore` 实测空 list | 暂不做 |
| 9 | 多镜像 | 4 个内置域名 3 个 TLS 失败 | 保留可用域名 + 发布页发现 + 诊断 |

## 三、❌ 源侧不可行（不做）

| # | 功能 | 原因（实测） |
|---|---|---|
| 1 | 每日签到 | `/login` 带图形验证码，无法自动登录 |
| 2 | 用户信息 `/jmme` | `/users/*` 302 到 `/login` |
| 3 | 收藏夹 / CSV 导出 | 同上，需要长登录态 |
| 4 | 角色 / 原作搜索 | 站点只有 标题 / 作者 / 标签 三个维度 |
| 5 | 日/周/月榜 | 榜单只有 新番/人气/完结 |
| 6 | 评论翻页 / 剧透 / 回复楼 | 评论数据本身为空 |

## 四、工程结论

- **直接复用 jmcomic 的下载骨架**：选择解析、页段前缀、分册规划、重试/部分成功、限额预检、页段去重、收尾汇总，语义一致；实现落在 `selection.py` / `download.py` / `packaging.py` / `progress.py` / `quota.py`。
- **必须新写**：`core/client.py`（aiohttp + 域名兜底 + 发布页发现）、`core/parsing.py`（SSR 页面正则）、`core/crypto.py`（正文图解密）、`services/catalog.py`。
- **明确不做**：签到、用户面板、收藏夹、CSV、评论。
- 命名与 ID 展示统一 `MW<数字>`，命令前缀统一 `mw`，详情命令 `mwv` 对齐 `jmv`。

## 五、实测踩到的坑（已修）

1. **正文图是加密的**：`data-r-src` 拿到的是 AES-128-CBC 密文，key=iv=`my2ecret782ecret`，解密后是 `RIFF....WEBP`。
   - 不处理表现为 `PIL.UnidentifiedImageError`；`core/crypto.py` 下载落盘前解密，文件头已是图片则跳过。
2. **图片最小体积阈值不能设 1024B**：存在 100~800B 的合法小图（分割线/空白页），降到 64B。
3. **属性名覆盖方法名**：`DownloadHandler.download` / `LibraryHandler.history` 被同名服务实例覆盖，`TypeError: object is not callable`；改名 `downloader` / `history_service`。
4. **聊天端把 `--area` 渲染成 `–area`**（BUG-007）：帮助和提示改单横线，解析兼容单/双横线。
5. **章节目标页段失效**（BUG-008）：`-c 1:201-400` 曾因话序号不匹配丢页段，退化成整话；改为只取冒号后的页段。
6. **测试会在仓库根生成 `./data`**：`import astrbot.api.event` 触发配置初始化按 cwd 落盘；`tests/_bootstrap.py` 切临时 cwd，仓库不再出现 `data/`。

## 六、命令清单（v0.2.1）

| 命令 | 作用 |
|---|---|
| `/mws <关键词> [页码]` | 全站搜索；纯数字先当书号 |
| `/mwt <标签> [页码]` | 标签浏览 |
| `/mwcat [标签] [页码] [-gender/-area/-end/-sort]` | 分类浏览，取值见 README |
| `/mwv <书号>` | 详情（`/mwd` 等价） |
| `/mwlist <书号> [页码]` | 话列表 |
| `/mw` / `/mwzip <目标...> [-c ...] [-latest N]` | 下载 PDF / ZIP；支持逐目标 `-c` |
| `/mwnow` / `/mwstop` | 进度 / 停止（管理员可 `-all`） |
| `/mwnext` + 「下页」 | 自动翻页 |
| `/mwrand [标签]` | 随机抽一本 |
| `/mwhis [页码\|clear]` | 下载历史 |
| `/mwsub <书号> \| list \| del <书号>` | 订阅更新 |
| `/mwdomain` | 配置域名 + 发布页域名连通性 |
| `/mwhelp`、`/mw` | 帮助（必选 `<>`、可选 `[]`） |
| `/mwupdate` | 更新日志 |

## 七、近期实测记录（2026-12-04）

- 搜索「魔咒」：去重后 24–28 条（两次请求站点返回数量不同）；标签「热血」45 条；`mwcat 韩漫 -area 韩漫` 45 条。
- 详情 `5203`：`🆔 MW5203`，96 话。
- `mw 5203 -c 2` → `MW5203_P002.pdf` 6.9MB；`mw 5203 -c 1:1-20` → `MW5203_P001_p001-020.pdf` 6.3MB。
- `mwzip 5203 -c 1-2` → `MW5203_P001-P002.zip` 6.7MB；`mwzip 5203 -c 1:1-10` → `MW5203_P001_p001-010.zip` 1.3MB。
- `mw 5203 -c 1 47471 -c 1:1-5` → 两本各自命名/页数正确，`成功 2/2，11.1MB`。
- `mw 31530507 -c 121-131` → `MW552481_P001_p121-131.pdf` 2.6MB（11 页）。
- `mw 552481,31530507 -c 1:1-10` → 只发 1 个 PDF，第二个目标提示「已在本批次发送过」。
- 批量与异常：`-c` + `-latest` 冲突、无效书号、越界话号均有中文提示，无 traceback。
