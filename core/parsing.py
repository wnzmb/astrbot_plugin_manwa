"""HTML 抽取：全部基于站点稳定标记，不引入 bs4/lxml 依赖。

站点是 PHP 模板服务端渲染，以下结构在 2026-12 实测稳定：
  列表卡片   <a href="/book/<id>" title="标题"><img data-home-src|data-original|src=...>
  详情字段   <p class="detail-main-info-author"><span ...-field>作者：</span><span ...-value>…</span>
  更新时间   <span class="detail-list-title-3">2026-12-04更新</span>
  标签       <a href="/booklist/?tag=a,b,c">
  话         <a href="/chapter/<id>" title="第1话 …">
  正文图     <img class="content-img" src="占位" data-r-src="真实地址" data-sort="1">
"""

import html as html_lib
import re

_WS = re.compile(r"\s+")
_TAG = re.compile(r"<[^>]+>")


def parse_positive_page(token, label: str = "页码") -> int:
    """严格解析正整数页码，0/负数/字母/符号都会抛出中文错误。"""
    if not re.fullmatch(r"\d+", str(token).strip()):
        raise ValueError(f"{label}必须是大于 0 的整数")
    value = int(token)
    if value < 1:
        raise ValueError(f"{label}必须是大于 0 的整数")
    return value


def clean(text: str) -> str:
    """去标签、反转义、压缩空白。"""
    if not text:
        return ""
    text = _TAG.sub("", text)
    text = html_lib.unescape(text)
    return _WS.sub(" ", text).strip()


def attr(tag: str, name: str) -> str:
    """从单个标签字符串里取属性值，兼容单双引号。"""
    match = re.search(name + r'\s*=\s*"([^"]*)"', tag)
    if not match:
        match = re.search(name + r"\s*=\s*'([^']*)'", tag)
    return html_lib.unescape(match.group(1)) if match else ""


def parse_cards(page_html: str) -> list[dict]:
    """列表页卡片：书号、标题、封面。同一本书在轮播里会重复，按书号去重。"""
    if not isinstance(page_html, str):
        return []
    cards: list[dict] = []
    seen: set[str] = set()
    for match in re.finditer(r"<a\s+[^>]*href=\"/book/(\d+)\"[^>]*>", page_html):
        book_id = match.group(1)
        if book_id in seen:
            continue
        block = page_html[match.start(): match.start() + 1800]
        img_match = re.search(r"<img[^>]*>", block, re.S)
        if not img_match:
            continue
        img = img_match.group(0)
        cover = (
            attr(img, "data-home-src")
            or attr(img, "data-original")
            or attr(img, "data-r-src")
            or attr(img, "data-src")
            or attr(img, "src")
        )
        if "/static/images/" in cover:
            cover = ""
        title = attr(match.group(0), "title")
        if not title:
            title_match = re.search(
                r'<p[^>]*class="[^"]*(?:manga-list-2-title|book-list-info-title|'
                r'rank-list-info-right-title)[^"]*"[^>]*>(.*?)</p>',
                block,
                re.S,
            )
            title = clean(title_match.group(1)) if title_match else ""
        if not title:
            continue
        seen.add(book_id)
        cards.append({"id": book_id, "title": title, "cover": cover})
    return cards


def parse_pagination(page_html: str) -> dict:
    """分页控件：当前页、可见页码、是否还有下一页。

    站点只渲染 2~5 的窗口页码，拿不到总页数，所以只判断“还有没有下一页”。
    """
    info = {"current": 1, "pages": [], "has_next": False}
    if not isinstance(page_html, str):
        return info
    seg = re.search(r'<ul class="pagination2"[^>]*>(.*?)</ul>', page_html, re.S)
    if not seg:
        return info
    body = seg.group(1)
    pages = [int(x) for x in re.findall(r'data-page="(\d+)"', body)]
    if pages:
        info["pages"] = sorted(set(pages))
        info["current"] = info["pages"][0]
    info["has_next"] = ("下一页" in body) or ("next" in body.lower())
    return info


def parse_chapters(page_html: str) -> list[dict]:
    """话列表：全量渲染，返回 [{id, title}]，按页面顺序（通常第1话在最前）。"""
    if not isinstance(page_html, str):
        return []
    chapters: list[dict] = []
    seen: set[str] = set()
    for match in re.finditer(r"<a\b[^>]*href=\"/chapter/(\d+)\"[^>]*>", page_html):
        chapter_id = match.group(1)
        if chapter_id in seen:
            continue
        tag = match.group(0)
        title = attr(tag, "title")
        if not title:
            end = page_html.find("</a>", match.end())
            title = clean(page_html[match.end(): end if end > 0 else match.end() + 200])
        seen.add(chapter_id)
        chapters.append({"id": chapter_id, "title": title})
    return chapters


def parse_detail(page_html: str) -> dict:
    """详情页字段。缺失的字段一律留空字符串，调用方自己兜底。"""
    data = {
        "title": "",
        "cover": "",
        "author": "",
        "status": "",
        "region": "",
        "kind": "",
        "description": "",
        "update_time": "",
        "tags": [],
    }
    if not isinstance(page_html, str):
        return data

    match = re.search(
        r'<h1[^>]*class="[^"]*detail-main-info-title[^"]*"[^>]*>(.*?)</h1>',
        page_html,
        re.S,
    )
    if match:
        data["title"] = clean(match.group(1))

    cover_block = re.search(
        r'<div[^>]*class="[^"]*detail-main-cover[^"]*"[^>]*>(.*?)</div>',
        page_html,
        re.S,
    )
    if cover_block:
        img = re.search(r"<img[^>]*>", cover_block.group(1), re.S)
        if img:
            data["cover"] = (
                attr(img.group(0), "data-original")
                or attr(img.group(0), "data-home-src")
                or attr(img.group(0), "data-r-src")
                or attr(img.group(0), "src")
            )
            if "/static/images/" in data["cover"]:
                data["cover"] = ""

    for field_match in re.finditer(
        r'<p[^>]*class="[^"]*detail-main-info-author[^"]*"[^>]*>(.*?)</p>',
        page_html,
        re.S,
    ):
        body = field_match.group(1)
        field_tag = re.search(r"<span[^>]*author-field[^>]*>(.*?)</span>", body, re.S)
        value_tag = re.search(r"<span[^>]*detail-main-info-value[^>]*>(.*?)</span>", body, re.S)
        if not field_tag or not value_tag:
            continue
        name = clean(field_tag.group(1)).rstrip("：:")
        value = clean(value_tag.group(1))
        if name == "作者":
            data["author"] = value
        elif "状态" in name:
            data["status"] = value
        elif "地区" in name:
            data["region"] = value
        elif "类别" in name:
            data["kind"] = value

    desc_match = re.search(
        r'<p[^>]*class="[^"]*detail-desc[^"]*"[^>]*>(.*?)</p>', page_html, re.S
    )
    if desc_match:
        data["description"] = clean(desc_match.group(1))

    time_match = re.search(
        r'<span[^>]*class="[^"]*detail-list-title-3[^"]*"[^>]*>(.*?)</span>',
        page_html,
        re.S,
    )
    if time_match:
        data["update_time"] = clean(time_match.group(1)).replace("更新", "").strip()

    tags: list[str] = []
    for tag_match in re.finditer(r'href="(/booklist/\?tag=[^"]+)"', page_html):
        href = html_lib.unescape(tag_match.group(1))
        query = href.split("tag=", 1)[-1]
        for tag in query.split(","):
            tag = tag.strip()
            if tag and tag not in tags:
                tags.append(tag)
    data["tags"] = tags
    return data


def parse_images(page_html: str) -> list[str]:
    """章节页正文图：按 data-sort 排序，过滤占位图与重复地址。"""
    if not isinstance(page_html, str):
        return []
    picked: list[tuple[int, str]] = []
    for img_match in re.finditer(r"<img\b[^>]*>", page_html, re.S):
        tag = img_match.group(0)
        if "content-img" not in tag:
            continue
        src = (
            attr(tag, "data-r-src")
            or attr(tag, "data-original")
            or attr(tag, "data-src")
            or attr(tag, "src")
        )
        if not src or "/static/images/" in src:
            continue
        try:
            sort = int(attr(tag, "data-sort") or 0)
        except ValueError:
            sort = 0
        picked.append((sort, src))
    picked.sort(key=lambda item: item[0])
    images: list[str] = []
    for _sort, src in picked:
        if src not in images:
            images.append(src)
    return images


def parse_category_tags(page_html: str) -> list[str]:
    """书库页筛选面板里的全部标签（去重、保序）。"""
    if not isinstance(page_html, str):
        return []
    tags: list[str] = []
    panel = re.search(r'(?s)panel-tags-container(.*?)(?:</ul>|</div>\s*</div>)', page_html)
    scope = panel.group(1) if panel else page_html
    for match in re.finditer(r"<a[^>]*>([^<]{1,20})</a>", scope):
        tag = clean(match.group(1))
        if tag and tag not in tags:
            tags.append(tag)
    return tags


RANK_NAMES = {"newest": "新番榜", "hot": "人气榜", "end": "完结榜"}
RANK_ALIASES = {
    "new": "newest",
    "newest": "newest",
    "新番": "newest",
    "新番榜": "newest",
    "hot": "hot",
    "人气": "hot",
    "人气榜": "hot",
    "popular": "hot",
    "end": "end",
    "完结": "end",
    "完结榜": "end",
}


def normalize_rank_type(value: str) -> str:
    """把 hot/new/end 或中文榜名统一成站点 data-type。"""
    return RANK_ALIASES.get((value or "").strip().lower(), "")


# 站点 data-type -> 用户可输入的展示名；`newest` 在帮助里只写 `new`，
# 提示文案必须用它，否则下一页命令看着像拼错了（E2E-05）。
RANK_DISPLAY = {"newest": "new", "hot": "hot", "end": "end"}


def display_rank_type(value: str) -> str:
    """把站点 data-type 转成帮助里写的展示名；未知值原样返回。"""
    key = (value or "").strip().lower()
    return RANK_DISPLAY.get(key, key)


def parse_rank_sections(page_html: str) -> list[dict]:
    """排行榜页：一个页面里同时渲染三个榜。

    <ul class="rank-list" id="rankList_2" data-type="hot" data-page="6">
      <a href="/book/47471" title="魔咒 (完整版)"> <li>…</li> </a>
    返回 [{"type": "hot", "name": "人气榜", "items": [{id,title,cover}]}]。
    """
    if not isinstance(page_html, str):
        return []
    sections: list[dict] = []
    pattern = re.compile(
        r'<ul[^>]*class="[^"]*rank-list[^"]*"[^>]*id="rankList_\d+"[^>]*>',
        re.S,
    )
    starts = [match.start() for match in pattern.finditer(page_html)]
    for index, start in enumerate(starts):
        tag_match = re.match(r'<ul[^>]*>', page_html[start:], re.S)
        tag = tag_match.group(0) if tag_match else ""
        rank_type = attr(tag, "data-type")
        if not rank_type:
            continue
        end = starts[index + 1] if index + 1 < len(starts) else len(page_html)
        # 只看本 ul 内部，避免把页脚推荐也算进来
        close = page_html.find("</ul>", start)
        if 0 < close < end:
            end = close
        items = parse_cards(page_html[start:end])
        sections.append(
            {
                "type": rank_type,
                "name": RANK_NAMES.get(rank_type, rank_type),
                "items": items,
            }
        )
    return sections
