"""系统命令：帮助、更新日志。"""

from astrbot.api.event import AstrMessageEvent

from ..core.version import VERSION


def build_help(settings) -> str:
    page_turn = (
        f"💡 {settings.page_turn_timeout} 秒内直接发「下一页/下页」也能翻页\n"
        if settings.page_turn_keyword_enabled
        else "💡 纯文本翻页已关闭，请用 /mwnext\n"
    )
    max_batch = int(getattr(settings, "max_batch_targets", 0) or 0)
    batch_hint = f"（每批最多 {max_batch} 个）" if max_batch > 0 else ""
    cover_hint = (
        "发送（命令 -pic 可临时关闭）"
        if getattr(settings, "send_cover", True)
        else "不发送（配置已关闭）"
    )
    if getattr(settings, "include_info_page", True):
        package_info = (
            "📎 打包信息：PDF 每册首页插入标题/作者/话号/页数；"
            "ZIP 根目录附漫画信息.txt"
        )
    else:
        package_info = (
            "📎 打包信息：已关闭信息页/漫画信息.txt，仅保留 PDF 标题属性"
        )

    def limit_text(value):
        value = int(value or 0)
        return "不限" if value <= 0 else f"{value} 个"

    daily_limit = limit_text(getattr(settings, "daily_file_limit", 0))
    hourly_limit = limit_text(getattr(settings, "hourly_file_limit", 0))
    return (
        f"📖 漫蛙插件 帮助 v{VERSION}\n"
        "━━━━━━━━━━━━━━━\n"
        "🔍 搜索：\n"
        "  /mws <关键词> [页码]              全站搜索\n"
        "  /mwt <标签> [页码]                按标签浏览\n"
        "  /mwcat [标签] [页码] [选项]        分类浏览\n"
        "    选项：-gender <受众> -area <地区> -end <状态> -sort <排序>\n"
        "    受众：全部 / 一般向 / BL向 / 禁漫 / TL向 / GL向\n"
        "    地区：全部 / 日漫 / 国漫 / 韩漫 / 台漫 / 其他 / 未分类\n"
        "    状态：全部 / 连载中 / 完结\n"
        "    排序：最新 / 最旧 / 收藏 / 新漫\n"
        "    例：/mwcat 韩漫 -area 韩漫 -sort 收藏\n"
        "    （前缀一个或两个连字符都认）\n"
        "  /mwrand [标签]                    随机抽一本\n"
        "  /mwrank [hot|new|end] [页码]      排行榜（人气/新番/完结）\n"
        "━━━━━━━━━━━━━━━\n"
        "📖 详情：\n"
        "  /mwv <漫画ID> [-author|-tag|-pic]  查详情（封面/作者/标签可隐藏）\n"
        "  /mwlist <漫画ID> [页码]           只看话列表（当前页带页数）\n"
        "  章节ID 误填会提示所属漫画，不会再说“已下架”\n"
        "  /mwd 与 /mwv 等价（旧写法保留）\n"
        "━━━━━━━━━━━━━━━\n"
        "⬇️ 下载：\n"
        f"  /mw <漫画ID|章节ID> [-c <话>] [-latest <N>]     下载 PDF（每 {settings.pdf_page_limit} 页一册）\n"
        f"  /mwzip <漫画ID|章节ID> [-c <话>] [-latest <N>]  下载 ZIP（{settings.zip_group_size} 话/册，{settings.zip_page_limit} 页上限）\n"
        "  /mw <id> -c 1-5                   第 1-5 话\n"
        "  /mw <id> -c 1,3,5                 指定话\n"
        "  /mw <id> -c 5:201-                第 5 话从 201 页续传\n"
        "  /mw <id> -c 5:201-400             第 5 话第 201-400 页\n"
        "  /mw <id> -latest 5                最新 5 话\n"
        f"  /mw id1,id2,id3                   批量下载{batch_hint}\n"
        "  /mw id1 -c 1-2 id2 -c 5:1-10      -c 只作用于紧邻的目标\n"
        "  /mw id1,id2 -c 1-2                逗号组共享一个 -c\n"
        "  /mwnow [-all]                     看下载进度（-all 管理员看全部）\n"
        "  /mwstop [-all]                    停止下载（-all 管理员停全部）\n"
        "━━━━━━━━━━━━━━━\n"
        "🔔 订阅：\n"
        "  /mwsub <漫画ID>                   订阅更新\n"
        "  /mwsub list                       查看当前会话订阅\n"
        "  /mwsub del <漫画ID>               取消订阅\n"
        "━━━━━━━━━━━━━━━\n"
        "📊 其他：\n"
        "  /mwhis [页码|clear]               下载历史\n"
        "  /mwhis -all [页码]                管理员看全部成员历史\n"
        "  /mwdisk                           查看缓存磁盘占用（管理员）\n"
        "  /mwclean [天数|all]               清理图片缓存（管理员，保留 metadata.json）\n"
        "  /mwwhoami                         查看自己的ID与管理员身份\n"
        "  /mwdomain [refresh]               域名状态；refresh（管理员）立即重抓发布页\n"
        "  /mwupdate                         查看更新日志\n"
        "  /mwhelp                           本帮助\n"
        "━━━━━━━━━━━━━━━\n"
        "📝 ID 写法：结果里的 [MW552481] 只填数字 552481\n"
        f"{page_turn}"
        f"📷 详情封面：{cover_hint}\n"
        f"{package_info}\n"
        f"⏳ 文件限额：每日{daily_limit}、每小时{hourly_limit}（0=不限）\n"
        "📦 下载会缓存原图，重复下载直接复用"
    )




# /mwupdate 的更新日志。维护约定（见 docs/版本与缺陷记录.md §3.2 T12）：
# 每发一版在顶部追加一个 `vX.Y.Z` 段 + 1~3 行用户可见变化即可，
# 不要为了「读 CHANGELOG.md」改造这个常量（打包后路径不可靠），也不要删这个命令。
CHANGELOG = """📝 更新日志

v0.3.29
· 修 PDF 关键词属性：/mw 产物的 /Keywords 不再逐字符插逗号（韩,漫,,, → 韩漫,15r,19r）
· 修 /mwrank 下一页提示：新番榜显示 /mwrank new 2，不再泄漏内部名 newest（newest 仍可输入）
· 测试环境补 AstrBot site-packages 路径，img2pdf 分支终于进单测
· 单测 274 → 285 例

v0.3.28
· 图片保留原文：output_image 打开后图片里不再做敏感词替换（同 jm），只有文本出口才脱敏
· 转图颗粒度收紧：空态提示（搜索无结果、历史/订阅为空、排行无内容、翻页无会话、已到末页）保持文本，命令可复制
· 订阅后台推送也走消息层：图片模式下多行推送转图，渲染失败回退脱敏文本
· 单测 264 → 274 例

v0.3.27
· 空态带下一步：/mwhis 无记录给下载示例、/mwrank 无内容给搜索入口、/mwnow 与 /mwstop 无任务给开始命令
· 用法带示例：/mwv、/mwlist、/mwhis、/mwrank、/mwsub 都补了可直接照抄的示例行
· 错误带下一步：/mwrank 超页给回到末页命令、-c 越界提示总话数并给 /mwlist 入口、未解析到 ID 给示例
· 群白名单拒绝文案补 enabled_groups 写法示例
· 单测 249 → 264 例（新增文案回归 tests/test_copy_tone.py）

v0.3.26
· 新增输出转图片（配置 output_image，默认关闭）：搜索/详情/话列表/排行榜/历史/订阅的多行结果渲染成 PNG 发送
· 只有多行内容才转图；错误、用法、进度、下载回执保持文本；图片里的文本已做敏感词替换（v0.3.28 起改为图片保留原文，文本才脱敏）
· /mwsub <书号> 与 /mwsub del <书号> 的成功回执强制转图；/mwsub list 走多行规则
· 新增配置 output_image_font（留空自动找微软雅黑 / Noto CJK / 文泉驿，找不到回退文本）
· 渲染缓存为内存 content-addressed LRU，不落盘；超长内容按 4000px 切图，最多 3 张
· 单测 214 → 249 例

v0.3.25
· 敏感词补 .乳 / .交 内置规则：/mws 巨乳 等关键词与结果标题自动转拼音，不再被 QQ 官方机器人判「消息内容违规」
· 屏蔽前先繁转简；/mwt 的拼音还原补 juru 兜底
· 单测 209 → 214 例

v0.3.24
· E2E 修复：/mws 纯数字查无此书直接报错，不再回落搜索展示无关结果
· /mwt 下一页命令改用可还原的拼音（如 renqi），不再显示 <关键词> 占位符
· 单测 205 → 209 例

v0.3.23
· 对抗性审计第三轮修复：裸 IPv6/zone id/IPv4 前导零主机名严格校验
· 历史条目级损坏过滤，不再在渲染时抛 AttributeError
· 翻页路由异常捕获并给出友好提示；群 ID 缺失时权限检查 fail-closed
· 单测 199 → 205 例

v0.3.22
· 对抗性审计第二轮修复：发送失败/取消时退还已扣文件额度
· 历史条目损坏时读取路径归一化，不再抛 KeyError
· 域名配置增加主机名白名单（空格/非法字符直接丢弃）
· 解析层对 None 入参返回空结构；翻页会话写入时清扫过期键
· 单测 191 → 199 例

v0.3.21
· 对抗性审计第一轮修复：清理 junction 越界、半成品 PDF/ZIP 复用、限额并发超发
· 下载产物先写临时文件再原子替换；中断残留不再被当成成品发送
· 插件停用/重载时取消在途下载任务；失败残留 .part 纳入 /mwclean 与 /mwdisk
· 封面原图改存本插件 downloads/MW{id}，不再写 jmcomic 目录
· /mwdomain refresh 仅限管理员；域名配置统一规范成纯主机名
· 修复历史条目损坏时的 AttributeError；ZIP 内目录名增加非法字符清洗
· 单测 176 → 191 例

v0.3.20
· 新增 /mwdisk：查看下载缓存、ZIP 输出、数据目录和磁盘剩余
· 新增 /mwclean [天数|all]：只删图片，保留 metadata.json，二次确认
· 新增 /mwwhoami：显示发送者 ID 和 AstrBot 管理员身份

v0.3.19
· 帮助页补详情封面、打包信息、日/小时文件限额，随配置变化
· 保留 mw 的多目标 -c 绑定说明

v0.3.18
· mwdomain 默认先发“正在获取可用域名...”；refresh 保留刷新提示
· 补“你配置的自定义域名”一行；状态读取失败给明确提示
· 配置新增 custom_domains，只取用户显式填写的域名

v0.3.17
· mwrand 对齐 jmrand：无标签走多榜随机，带标签走站内搜索第 1 页
· 补“正在抽”提示；输出改为标题/ID/标签/话数页数的紧凑卡片
· 去掉随机路径的 restore_tag；空结果文案对齐 jm
· 详情失败仍保留 mw 的简版降级

v0.3.16
· mwsub 空列表文案改为两行，补“订阅更新”用法
· 订阅异常改用分级提示：查无 / 网络失败 / 其他错误

v0.3.15
· mwsub 对齐 jmsub：ID 规范化、章节 ID 拦截、空话列表拒绝、删除规范化
· 重复订阅提示“已更新订阅基线”；订阅间隔为 0 时明确不推送
· 订阅推送改为 jm 格式，增加检查锁、请求间隔与失败退避
· subscriptions.json 非 dict 时按空订阅处理

v0.3.14
· mwhis 普通历史版式对齐 jmhis：📜 标题、编号单条、标题截 30 字、只显示大小/时间
· 删除 history_all_enabled；管理员 -all 与 jm 一样直接按管理员身份读取
· history.json 非 dict 时按空历史处理，避免损坏文件导致 .get 报错

v0.3.13
· mwnext 对齐 jmnext：无会话文案、先清会话再翻页、末页判断、未知路由静默
· 纯文本“下一页/下页”无权限时静默

v0.3.12
· 配置 schema 与 jm 对齐：共同项默认值/滑杆一致，domain 支持多域名
· 移除 img_host / extra_domains / download_concurrency，新增 photo_threads / image_threads
· 话下载与单话图片分别按 photo_threads / image_threads 并发

v0.3.3
· mwlist 版式对齐 jmlist：发送「📚 获取 MW{ID} 的话列表...」，头部带共N话/第x页
· 话行后带网站话序号说明，底部给「下载单话 / 下载全本」
· 页码超范围不再夹到末页，改为明确提示；最后一页也保留翻页会话

v0.3.2
· mwv 先发「🔍 查询 MW{ID} ...」，支持 -author 不带作者、-tag 不带标签、-pic 不发封面
· 详情底部改为「/mwlist 话列表 | /mw PDF | /mwzip ZIP」，删掉页数抓取说明
· 封面原图存到 jmcomic 的 downloads/MW{ID}/cover.{后缀}，/jmclean 可一并清理

v0.3.1
· mwv 详情加分隔线，标签/简介全量输出，总页数按缓存显示，最后更新时间固定显示
· 封面转 MW{ID}_封面.pdf 发送

v0.3.0
· 新增 /mwrank：人气榜 / 新番榜 / 完结榜（/rank 一页三榜，按 10 条分页）
· mwv 显示前 10 话并带页数；mwlist 当前页带页数；抓过的页数写进 metadata.json，下次直接复用
· 页数补齐按 jmcomic 做法：只补可见的话（10 条），后台再预取 2 页；并发 3，10 话合并落盘
· mwv/mwlist 误填章节 ID 时提示所属漫画与「只下这一话」命令，不再误报“已下架或域名变更”
· 内置域名去掉 manwarv.cc / manwart.cc / manwaro.cc（实测 TLS 全失败）
· 域名池改为每日自动刷新：发布页候选必须通过内容校验（能打开漫蛙页面）才入池，防 302 到 Google 的假 200
· /mwdomain 显示自动刷新时间与每个候选的校验结果，/mwdomain refresh 手动重刷
· 新增配置 page_prefetch_pages（默认 2）、domain_refresh_hours（默认 24）

v0.2.1
· 多目标支持逐个指定：`/mw 5203 -c 1-2 47471 -c 5:1-10`，-c/-latest 只作用于紧邻的目标；逗号组共享同一个 -c
· 修复章节目标页段失效：`/mw 31530507 -c 201-210` 以前会下整话，现在只下指定页
· 帮助补多目标示例

v0.2.0
· 下载流程按 jmcomic 重写：目标识别 → 话/页段选择 → 按话下载（重试/部分成功）→ 分册规划 → 限额预检 → 打包发送 → 收尾汇总
· 页段请求只拉 1..最大结束页 的连续前缀，后续更大页码只补差额，不再整话重下
· 整话失败按 download_retry_times 轮重试，连续两轮失败自动切换源站域名；多轮后仍有缺图则先发已完成页
· PDF 整章优先、单章超上限才按页切；ZIP 同时受话数与页数双上限约束；不连续话命名 P031,P035
· 文件命名统一 MW{书号}_P{话:03d}，页段追加 _p起始-结束；PDF 首页信息封面 + 标题/作者元数据
· 输出文件比源图片新时直接复用；ZIP 改 DEFLATE 压缩
· 发送前预检日/小时限额，超限时给出「稍后继续：/mw <id> -c ...」续传命令；收尾汇总显示额度状态
· 本批次已发送的页段自动去重；QQ 官方消息预算不足时省略收尾汇总
· /mwnow 显示「已完成 X/Y 页」与打包阶段；/mwstop 文案对齐

v0.1.5
· 新增配置 list_page_limit：搜索结果每条消息最多显示几条（0=不截断，默认 0）
· 帮助页补全 /mwcat 的可选值：受众 / 地区 / 状态 / 排序分别能填什么，并给一行示例
· 分类相关提示里的选项改单横线（聊天端会把两个连字符渲染成 –），解析同时兼容单双横线
· 版本号收敛到 core/version.py，帮助与日志不再各写一份

v0.1.4
· 详情命令改为 /mwv（和 jmcomic 的 jmv 对齐），/mwd 保留为别名
· 帮助重写：必选参数用 <尖括号>、可选参数用 [方括号]，/mw 和 /mwhelp 都输出完整帮助
· 所有 ID 统一显示为 MW{数字}（详情/话列表/搜索结果/历史/订阅/下载提示）
· /mwdomain 会去官方发布页抓当前域名池，和配置里的域名一起做连通性检测

v0.1.3
· 修复 `/mwsub <书号> del` 词序写反时变成重复订阅的问题，现在会正常取消
· 修复只用章节号下载时书名带「-在线阅读-漫蛙漫画」站点后缀的问题
· 修复 `/mwstop` 连发两条停止回复的问题，现在只回一条
· 只用章节号下载时话序按标题解析（第 11 话就是 P011），不再一律 P001

v0.1.2
· 自定义敏感词改成和 jmcomic 一致：多行文本框，每行 `敏感词=拼音`
· 新增「敏感词过滤」开关；输出的标题/标签会被替换成拼音
· 用显示的拼音做 /mwt、/mwrand 搜索时会自动还原成原词

v0.1.1
· 修复 requirements 里 pycryptodome 版本下限写错（写成 10.0.0，实际只有 3.x/4.x），
  这个错误会让 AstrBot 安装依赖直接失败
· 移除未使用的 reportlab / PySocks / PyYAML，新增 aiohttp-socks，依赖更少更稳

v0.1.0
· 新建插件：搜索 / 标签 / 分类 / 详情 / 话列表
· PDF 分册、ZIP 合并、缓存复用、断点续传
· 下载进度、停止、文件限额、下载历史
· 订阅更新、自动翻页、群白名单、代理、敏感词、简繁转换
· 已知限制：搜索非字段限定、列表无总数、无每话页数、榜单只有站内三榜
"""


class SystemHandler:
    def __init__(self, settings, access, client, messaging):
        self.settings = settings
        self.access = access
        self.client = client
        self.messaging = messaging

    async def help(self, event: AstrMessageEvent):
        yield self.messaging.plain(event, build_help(self.settings))

    async def changelog(self, event: AstrMessageEvent):
        yield self.messaging.plain(event, CHANGELOG)
