"""系统命令：帮助、更新日志。"""

from astrbot.api.event import AstrMessageEvent

HELP_TEXT = """📖 漫蛙插件命令（v0.1.3）

【找漫画】
/mws <关键词> [页码]     全站搜索（标题/作者/标签）
/mwt <标签> [页码]       按标签浏览
/mwcat                   分类浏览，支持受众/地区/状态/排序
  例：/mwcat 韩漫 --area 韩漫 --sort 收藏
/mwrand [标签]           随机抽一本
/mwd <书号>              看详情
/mwlist <书号> [页码]    看话列表

【下载】
/mw <书号|章节号> [-c 话] [-latest N]     下载为 PDF
/mwzip <书号|章节号> [-c 话] [-latest N]  下载为 ZIP
  -c 写法：1-5 / 1,3,5 / 5:201- / 5:201-400
  -latest 5：最新 5 话
/mwnow                   看自己的下载进度
/mwstop                  停止自己的下载

【其它】
/mwsub <书号>            订阅更新（del 取消 / list 查看）
/mwhis [页码|clear]      下载历史
/mwdomain                域名连通性检测
/mwhelp                  本帮助

翻页：列表底部会给出下一条命令，也可以直接发「下一页」。
下载范围：/mw 只支持标 ✅ 的能力，签到/收藏/评论暂不支持。"""

CHANGELOG = """📝 更新日志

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
        yield self.messaging.plain(event, HELP_TEXT)

    async def changelog(self, event: AstrMessageEvent):
        yield self.messaging.plain(event, CHANGELOG)
