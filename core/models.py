"""漫蛙的数据模型：漫画、话、下载目标。"""

from dataclasses import dataclass, field


@dataclass
class Chapter:
    """一话。id 是站点章节 id（/chapter/<id> 的数字部分）。"""

    id: str
    title: str = ""
    index: int = 0  # 从 1 开始的话序号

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
