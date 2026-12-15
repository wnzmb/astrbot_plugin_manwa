"""测试环境引导：把插件目录和 AstrBot 的 astrbot 包加进 sys.path。

AstrBot 的包在 <安装目录>/backend/app/astrbot，插件运行时由后端注入路径；
单独跑 unittest 时需要自己补上，否则 import astrbot 会失败。
可用环境变量 ASTRBOT_APP 指定，默认探测常见的 Windows 安装位置。

运行时的第三方依赖（img2pdf 等）装在 `<.astrbot>/data/site-packages`，
测试解释器默认看不到；不补这条路径，`build_pdf` 会永远走 Pillow 回退，
PDF 元数据相关的缺陷就测不出来（BUG-011 就是这么漏掉的）。
可用环境变量 ASTRBOT_SITE_PACKAGES 指定。
"""

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def setup_astrbot_path() -> None:
    plugin_parent = str(ROOT.parent)
    if plugin_parent not in sys.path:
        sys.path.insert(0, plugin_parent)

    candidates = [
        os.environ.get("ASTRBOT_APP", ""),
        r"D:\Program Files\AstrBot\backend\app",
        str(Path.home() / "AstrBot" / "backend" / "app"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate, "astrbot").is_dir() and candidate not in sys.path:
            sys.path.insert(0, candidate)

    # AstrBot 运行时的第三方依赖（img2pdf 等），默认不在测试解释器路径里。
    site_candidates = [
        os.environ.get("ASTRBOT_SITE_PACKAGES", ""),
        r"C:\Users\Administrator\.astrbot\data\site-packages",
        str(Path.home() / ".astrbot" / "data" / "site-packages"),
    ]
    for candidate in site_candidates:
        if candidate and Path(candidate).is_dir() and candidate not in sys.path:
            sys.path.append(candidate)

    # astrbot 被 import 时会在当前目录建 ./data（默认配置 + t2i 模板），
    # 测试没有写盘需求，切到临时目录，避免污染插件仓库。
    if not os.environ.get("MANWA_TEST_KEEP_CWD"):
        os.chdir(tempfile.mkdtemp(prefix="manwa-tests-"))
