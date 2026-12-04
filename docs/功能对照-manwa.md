# 漫蛙（manwa）插件功能对照

> 对照基准：`astrbot_plugin_jmcomic` v0.7.26
> 判定依据：2026-12-04 对 `manwarp.cc`（SSR 站）的真实请求实测，不是推测。
> 符号说明：✅ 可做且第一轮已实现 ｜ 🟡 可做但要降级或额外成本 ｜ ❌ 源侧不可行

## 一、✅ 已具备、第一轮已实现

| # | 功能 | JM 插件做法 | manwa 实测 | 本插件实现 |
|---|---|---|---|---|
| 1 | 全站搜索 + 翻页 | `/jms 关键词 [页码]` | `/search?keyword=&page=`，每页 30~33 条，`?page=` 真实生效 | `/mws` → `services/catalog.py` |
| 2 | 标签搜索 | `/jmt 标签` | `/booklist?tag=xxx`，每页 45 条；`/search` 也能命中标签词 | `/mwt` |
| 3 | 详情面板 | `/jmv <id>` | 详情页有标题、作者、更新状态、地区、类别、标签、简介、更新时间 | `/mwd` |
| 4 | 话列表 | `/jmlist <id>` | `a[href^='/chapter/']` 全量渲染，实测 53 话 / 130 话一次取全 | `/mwlist` |
| 5 | 整本下载 | `/jm <id>` | 章节页 `data-r-src` 全量图片，按 `data-sort` 排序 | `/mw <id>` |
| 6 | 单话 / 批量下载 | `/jm <id> -c 31` / `id1,id2` | 章节 id 直达 `/chapter/<id>` | `/mw <id> -c ...` |
| 7 | 页段续传 | `-c 5:201-` | 图片是带序号的独立 URL，可按页切片 | ✅ 插件侧解析 |
| 8 | PDF 按页分册 | `pdf_page_limit` | 与源无关 | `services/packaging.py` |
| 9 | ZIP 按话数+页数合并 | `zip_group_size` / `zip_page_limit` | 与源无关 | 同上 |
| 10 | 图片缓存复用 | 缓存目录 + `metadata.json` | 与源无关 | `services/cache.py` |
| 11 | 下载重试 | `download_retry_times` | 与源无关 | `services/download.py` |
| 12 | 实时进度 `/mwnow` | 任务登记 + 计数 | 与源无关 | `core/state.py` |
| 13 | 停止下载 `/mwstop` | task.cancel | 与源无关 | 同上 |
| 14 | 文件限额 / 发送间隔 | 本地计数 | 与源无关 | `services/quota.py` |
| 15 | 分类浏览 | JM 插件没有 | 31 个可用标签 + 受众/地区/状态/排序 4 维筛选（SSR 查询参数） | `/mwcat` |
| 16 | 随机抽漫 | 榜单随机 | 随机标签 + 随机页即可 | `/mwrand` |
| 17 | 订阅更新推送 | 对比 `photo_id` 集合 | 详情页可拿全量章节 id + `updateTime` | `/mwsub` |
| 18 | 下载历史 | JSON 存储 | 与源无关 | `/mwhis` |
| 19 | 自动翻页 | 会话 + `下一页` | 与源无关 | `/mwnext` |
| 20 | 群白名单 | `allow_group` / `enabled_groups` | 与源无关 | `services/access.py` |
| 21 | 代理 | HTTP / SOCKS5 | 与源无关（aiohttp） | `core/client.py` |
| 22 | 敏感词 / 简繁转换 | pypinyin + zhconv | 与源无关 | `services/text.py` |
| 23 | 域名诊断 | `/jmdomain` | 实测 4 个域名只有 `manwarp.cc` 可连 | `/mwdomain` |

## 二、🟡 可做但要降级

| # | 功能 | 差在哪 | 降级方案 |
|---|---|---|---|
| 1 | 作者搜索 `/jma` | `/search` 能命中作者名（搜「李成治」33 条），但**不是字段限定**，标题含同词的也会混进来 | 并入 `/mws`，不做独立命令；或在结果里标注「未限定字段」 |
| 2 | 搜索总数「共 N 条」 | 搜索页没有 total 字段，分页控件只渲染 2~5 窗口 | 只报「本页 30 条」，翻到空页即结束 |
| 3 | 每话页数 | 章节项只有标题（`<a title="第1话 …">`），无页数；要页数必须抓整章页 | 默认不显示；`/mwlist -p` 时按需抓当前页 |
| 4 | 6 种排序 | 站点只有 最新 / 最旧 / 收藏 / 新漫 | 保留 4 种，其余参数给出提示 |
| 5 | 图片格式 | 正文图是 **AES-128-CBC 加密的 webp**（key=iv=`my2ecret782ecret`），`binary/octet-stream` | `core/crypto.py` 解密后再用 Pillow 转 JPEG；ZIP 保留解密后的原图 |
| 6 | 排行榜 | `/rank` 只有新番/人气/完结，没有日/周/月 | 后续做 `/mwrank hot/end/new` |
| 7 | 评论 | `/commentmore` 接口存在，但含人气榜首在内实测 3 本都是空 list | 暂不做，等有真实数据 |
| 8 | 多镜像 | 4 个域名 3 个 TLS 失败 | 只保留可用域名 + 诊断命令 |

## 三、❌ 源侧不可行（不做）

| # | 功能 | 原因（实测） |
|---|---|---|
| 1 | 每日签到 | `/login` 表单带**图形验证码** `<img id="captcha" src="/captcha">`，无法自动登录 |
| 2 | 用户信息 `/jmme` | `/users/*` 全部 302 到 `/login` |
| 3 | 收藏夹 / CSV 导出 | 同上，且需要长登录态 |
| 4 | 角色 / 原作搜索 | 站点只有 标题 / 作者 / 标签 三个维度 |
| 5 | 日/周/月榜 | 榜单是 新番/人气/完结，没有时间维度 |
| 6 | 评论翻页 / 剧透 / 回复楼 | 评论数据本身为空 |

## 四、工程结论

- **零改动复用**：打包（PDF/ZIP）、缓存、重试、进度、停止、限额、白名单、历史、翻页会话、拼音/简繁、代理。
- **需要新写**：`core/client.py`（aiohttp + 域名兜底）、`core/parsing.py`（正则抽取列表/详情/章节/图片）、`services/catalog.py`。
- **整体删除**：签到、用户面板、收藏夹、CSV 导出、评论。
- 第一轮交付范围就是本文「一、✅」全部条目。

## 五、实测踩到的坑（第一轮已修）

1. **正文图是加密的**：直接下载 `data-r-src` 得到的不是 webp，是 AES-128-CBC 密文。
   - key 与 IV 同为 `my2ecret782ecret`，解密后是标准 `RIFF....WEBP`，带 PKCS7 填充。
   - 不处理会表现为 `PIL.UnidentifiedImageError: cannot identify image file`。
   - 代码位置：`core/crypto.py`，下载落盘前自动解密；文件头已是图片则跳过（兼容站点以后取消加密）。
   - 依赖新增 `pycryptodome`（`requirements.txt`）。
2. **图片最小体积阈值不能设 1024B**：章节里存在 100~800B 的合法小图（分割线/空白页），原阈值会把它们判成失败并让整话报错。已降到 64B。
3. **属性名覆盖方法名**：`DownloadHandler.download` / `LibraryHandler.history` 一度被同名服务实例覆盖，命令直接 `TypeError: object is not callable`。已改名为 `downloader` / `history_service`。
4. **命令前缀**：与 jmcomic 的 `jm` 对齐，全部用 `mw`。

## 六、第一轮命令清单（均已联网跑通）

| 命令 | 作用 |
|---|---|
| `/mws 关键词 [页码]` | 全站搜索；纯数字先当书号 |
| `/mwt 标签 [页码]` | 标签浏览 |
| `/mwcat [标签] [页码] [--gender/--area/--end/--sort]` | 分类浏览 |
| `/mwd 书号` | 详情 |
| `/mwlist 书号 [页码]` | 话列表 |
| `/mw` / `/mwzip` | 下载（PDF / ZIP），支持 `-c`、`-latest`、批量书号 |
| `/mwnow` / `/mwstop` | 进度 / 停止（管理员可 `-all`） |
| `/mwnext` + 「下一页」 | 自动翻页 |
| `/mwrand [标签]` | 随机抽一本 |
| `/mwhis [页码\|clear]` | 下载历史 |
| `/mwsub 书号 \| list \| del 书号` | 订阅更新 |
| `/mwdomain` | 域名连通性诊断 |
| `/mwhelp` / `/mwupdate` | 帮助 / 更新日志 |

实测记录（2026-12-04，本机）：

- 搜索「魔咒」20 条、标签「热血」45 条、`/mwcat 韩漫 --area 韩漫` 45 条。
- 详情 `552481`：53 话，第 1 话 131 张图。
- `/mw 552481 -c 1:1-3` → 3 页 PDF（373KB）；`/mwzip` → ZIP（182KB）。
- `/mw 5203 -c 1-2` 46 页 → 按 `pdf_page_limit=10` 拆成 5 个 PDF；ZIP 按 `zip_page_limit=25` 拆成 2 个。
- 批量 `/mw 5203,47471 -c 1:1-2` → 两本各 1 个 PDF，历史各记 1 条。
- `/mwdomain`：`manwarp.cc` 200，其余 3 个域名 TLS 连接失败。
- 订阅增/查/删、历史、随机抽漫、无效书号与越界话号的报错文案均已验证。

