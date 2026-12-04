"""漫蛙的数据模型：漫画、话、下载目标。"""

from dataclasses import dataclass, field


@dataclass
class Chapter:
    """一话。id 是站点章节 id（/chapter/<id> 的数字部分）。"""

    id: str
    title: str = ""
    index: int = 0  # 从 1 开始的话序号
    pages: int = 0  # 服务端页数；列表接口不给，补抓后写入 metadata 复用

    def display(self) -> str:
        name = self.title or f"第{self.index}话"
        return f"P{self.index:03d} {name}"


@dataclass
class Comic:
    """一本漫画。id 是站点书号（/book/<id> 的数字部分）。"""

    id: str
    title: str = ""
    cover: str = ""
    author: str = ""
    status: str = ""
    region: str = ""
    kind: str = ""
    description: str = ""
    update_time: str = ""
    tags: list[str] = field(default_factory=list)
    chapters: list[Chapter] = field(default_factory=list)

    @property
    def chapter_count(self) -> int:
        return len(self.chapters)

    def find_chapter(self, chapter_id: str) -> Chapter | None:
        for chapter in self.chapters:
            if chapter.id == str(chapter_id):
                return chapter
        return None

    def chapter_by_index(self, index: int) -> Chapter | None:
        for chapter in self.chapters:
            if chapter.index == index:
                return chapter
        return None


@dataclass
class PageUnit:
    """打包单元：一话里的一个连续页段（整话时 start=1、end=total）。

    和 jmcomic 的 PageUnit 同构：`partial` 表示只取了整话的一部分，
    文件名要带 `_p起始-结束` 后缀，避免和整话文件重名。
    """

    index: int  # 话序号（第几话）
    chapter: Chapter
    start: int
    end: int
    total: int  # 服务端总页数，未知时 0

    @property
    def pages(self) -> int:
        return max(0, self.end - self.start + 1)

    @property
    def partial(self) -> bool:
        if self.total <= 0:
            return False
        return self.start > 1 or self.end < self.total

    def clamped(self, image_count: int) -> "PageUnit":
        """按实际图片数夹取页码，但保留总页数用于判断 partial。"""
        count = max(0, int(image_count))
        if count <= 0:
            return self
        start = max(1, min(self.start, count))
        end = min(self.end, count)
        return PageUnit(self.index, self.chapter, start, end, max(self.total, count))


@dataclass
class PageSlice:
    """页段：start 为空表示从第 1 页，end 为空表示到最后一页（1 基，含端点）。"""

    chapter_index: int
    start: int | None = None
    end: int | None = None

    def apply(self, images: list) -> list:
        begin = (self.start or 1) - 1
        stop = self.end if self.end else len(images)
        return images[max(0, begin): max(0, stop)]

    def label(self) -> str:
        return f"p{self.start or 1:03d}-{self.end if self.end else ''}"
