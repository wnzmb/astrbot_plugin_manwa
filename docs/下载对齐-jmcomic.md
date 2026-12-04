# 下载实现对齐 jmcomic（v0.2.1）

对照对象：`astrbot_plugin_jmcomic` 的下载链路
（`handlers/download.py`、`services/download_runner.py`、`services/download.py`、
`services/selection.py`、`services/packaging.py`、`services/progress.py`、`services/quota.py`）。

## 一、链路

```
解析参数 → 目标识别（书号/章节号）→ 选话/页段 → 按话下载（重试/部分成功）
        → 分册规划 → 本批次页段去重 → 限额预检 → 打包 → 发送 → 历史 → 收尾汇总
```

jmcomic 用 `DownloadRunner` 串这条链，manwa 放在 `handlers/download.py:_run/_download_target`，
原因是 manwa 的目标解析更短，没必要再拆一层 runner。

## 二、逐项对照

| 能力 | jmcomic | manwa v0.2.1 | 状态 |
|---|---|---|---|
| 参数解析 | `parse_download_args`：未知选项报错、`-latest` 校验正整数 | `DownloadHandler.parse_args` 同规则 | ✅ |
| 多目标 | `split_targets` 逗号拆分 + 去重（共享一个 `-c`） | 逗号拆分 + 去重；`-c` 可逐目标 | ✅ |
| 逐目标 `-c` / `-latest` | ❌ 只取 `args[1]`，第二个位置参数直接报错，批量共用一个 `expr` | `-c` 绑定紧邻目标组，逗号组共享；去重键 `(target, expr, latest)` | ✅（manwa 领先，v0.2.1） |
| 目标识别 | 先章节后漫画的探测 + 类型缓存 | 先详情后章节页（`_resolve`） | ✅（顺序相反，因为 manwa 书号详情更快） |
| 话选择 | `select_chapters` 宽容解析，invalid/notes | 同名函数，同一套语义 | ✅ |
| 页段 | `5:201-400`、`5:201-`、多页段合并 | 同 | ✅ |
| 页段下载优化 | `page_limit()` 只拉 1..N 前缀 | `ensure_chapter(max_page=)` 只拉 1..N | ✅ |
| 整话重试 | `download_retry_times`，最少 8 次 | 最少 3 次，`download_retry_interval` 间隔 | ✅（次数下限不同） |
| 部分失败 | 有图就先发，缺图留缓存 | 返回 `partial=True`，发已完成页并提示 | ✅ |
| 域名切换 | `client.failover_domain()` | `ManwaClient.failover_domain()`（连续两轮失败才切） | ✅ |
| 缓存复用 | 逐章 `chapter_complete` 判定 | 记录服务端页数，逐章判定 | ✅ |
| PDF 规划 | 整章优先，单章超限按页切 | 同（`expand_page_units` + `pack_units`） | ✅ |
| ZIP 规划 | 话数 + 页数双上限 | 同 | ✅ |
| PDF 封面 | 系统 CJK 字体生成标题页 | 同（`make_cover_image`） | ✅ |
| PDF 元数据 | title/author/subject/keywords | 同（`build_pdf(..., metadata)`） | ✅ |
| ZIP 压缩 | `ZIP_DEFLATED` | 同（原为 STORED） | ✅ |
| 命名 | `JM{id}_P031-P035`、`_p031-050`、非连续 `P031,P035` | `MW{id}_...` 同一规则 | ✅ |
| 产物复用 | `output_fresh` 比对 mtime | 同 | ✅ |
| 页段去重 | `add_sent_ranges` / `filter_duplicate_selections` | `add_sent_ranges` / `filter_duplicate_units` | ✅ |
| 限额预检 | 打包前 `quota_reached` + `block_text` + 续传表达式 | 同，续传命令为 `/mw <id> -c ...` | ✅ |
| 额度状态 | 收尾汇总附 `status_text` | 同 | ✅ |
| 进度 | `ActiveDownloadService`，页数 done/total、打包阶段 | 同（`services/progress.py`） | ✅ |
| `/jmnow` / `/mwnow` | 单人页数进度 + `-all` 列表 | 同，ID 用 `MW` | ✅ |
| `/jmstop` / `/mwstop` | 取消任务；管理员 `-all` | 同 | ✅ |
| 消息预算 | QQ 官方 4/5 条，预算不足省略汇总 | `MessagingService.message_budget` 同 | ✅ |
| 收尾汇总 | 成功 x/y、文件数、总 MB、失败目标 | 同 | ✅ |

## 三、有意不做

| 项 | 原因 |
|---|---|
| 下载计数调侃（`tease_for_count`） | 属于 jmcomic 的彩蛋，不属于下载机制；manwa 先不加 |
| `ProgressDownloader` 钩子混入、`jmcompat` 跨代类 | 依赖 jmcomic 库内部的 `download_album_async` 钩子；manwa 自己实现下载循环，没有这层 |
| 单章 `ensure_photo_downloaded` 后再补页 | manwa 在下载阶段已按 `max_page` 拉够，打包前再做一次兜底补下载 |
| `/jmstop` 后 jmcomic 会由 handler 再回一条「已停止」 | manwa 保持 BUG-005 的修复：只由 `/mwstop` 回一条，避免重复消息 |

## 四、已知差异

- 重试次数：jmcomic 最少 8 次（库侧失败模型更复杂），manwa 最少 3 次、默认取配置值，避免弱网时单话卡太久。
- 页数来源：manwa 没有独立详情接口，页数在拉章节页时顺带写入 `metadata.json.chapter_pages`；jmcomic 有 `page_arr`。
- 图片解密：manwa 正文图是 AES-128-CBC 的 webp，单图下载落盘前解密；这是站点差异，不是流程差异。

## 五、v0.2.1 增量（逐目标 `-c` 与章节页段）

- `parse_args()` 返回 `[{target, expr, latest}]`：`-c` / `-latest` 只作用于紧邻的目标组，逗号组共享；写在最前面才作为默认值。
- 去重键从 `target` 改为 `(target, expr, latest)`，同一本书的两个不同页段不会被误去重。
- **BUG-008**：章节目标（`31530507`）带 `-c 1:201-400` 时，旧实现走 `select_chapters`（合成漫画只有 1 话，话序号不匹配）导致页段丢失、退化成整话。现改为只取冒号后的页段，`-c 121-131` 与 `-c 1:121-131` 等价。
- 实机：`mw 5203 -c 1 47471 -c 1:1-5` → `MW5203_P001.pdf`（9.0MB）+ `MW47471_P001_p001-005.pdf`（2.1MB），汇总 2/2；`mw 31530507 -c 121-131` → `MW552481_P001_p121-131.pdf`（2.6MB，11 页）。
- 单测 73 例，`tests/test_download_args.py` 覆盖逗号组共享、逐目标绑定、冲突、缺值、非法选项。
