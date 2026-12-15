"""产物打包：PDF 合成（封面/元数据/按页分册）、ZIP（按话+页数合并）、命名与复用。

对齐 jmcomic 的 `services/packaging.py`：
- 输出文件比源图片新时直接复用（重复执行命令不再重新打包）；
- PDF 首页是信息封面，并写入标题/作者/主题/关键词元数据；
- PDF 以页段为单位分册：整章优先，单章超限按页切；
- ZIP 内每话一个目录，页段目录带 `_p起始-结束`；
- 文件名：单话 `MW{书号}_P{话:03d}`，多话 `MW{书号}_P031-P035`，
  页段追加 `_p031-050`，不连续话用 `P031,P035`。
"""

from __future__ import annotations

import os
import re
import time
import uuid
import zipfile
from pathlib import Path

from astrbot.api import logger


def _find_cjk_font(size: int):
    from PIL import ImageFont

    candidates = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\simsun.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ]
    for path in candidates:
        try:
            if Path(path).is_file():
                return ImageFont.truetype(path, size)
        except Exception:
            continue
    return None


class PackagingService:
    def __init__(self, settings, cache):
        self.settings = settings
        self.cache = cache

    # ---------------- 通用 ----------------
    @staticmethod
    def output_fresh(output: Path, source_dirs=None) -> bool:
        """输出存在且不比源图片/元数据旧时直接复用。"""
        output = Path(output)
        if not output.exists():
            return False
        # 只有“看起来完整”的旧文件才允许复用：中断留下的半成品
        # （zip 缺 PK 头、pdf 缺 %PDF 头、0 字节）必须重新生成。
        try:
            size = output.stat().st_size
            if size <= 0:
                return False
            with output.open("rb") as handle:
                head = handle.read(5)
                suffix = output.suffix.lower()
                if suffix == ".zip":
                    # 半成品 zip 往往有 PK 头但缺中央目录结束记录。
                    handle.seek(max(0, size - 65557))
                    if b"PK\x05\x06" not in handle.read():
                        return False
                elif suffix == ".pdf":
                    if not head.startswith(b"%PDF"):
                        return False
                    handle.seek(max(0, size - 2048))
                    if b"%%EOF" not in handle.read():
                        return False
        except OSError:
            return False
        if not source_dirs:
            return True
        try:
            out_mtime = output.stat().st_mtime
            for source in source_dirs:
                path = Path(source)
                files = [path] if path.is_file() else path.rglob("*")
                for item in files:
                    if item.is_file() and item.stat().st_mtime > out_mtime:
                        return False
            return True
        except Exception:
            return False

    def _temp_dir(self, kind: str) -> Path:
        path = self.settings.zip_dir / f".tmp_{kind}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @staticmethod
    def _output_temp(output_path: Path) -> Path:
        """输出先写同目录临时文件，成功后再原子替换，避免半成品被当成成品。"""
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        return output_path.with_name(f".{output_path.name}.{uuid.uuid4().hex}.tmp")

    @staticmethod
    def _publish(temp_path: Path, output_path: Path) -> Path:
        os.replace(temp_path, output_path)
        return output_path

    def _to_jpeg(self, source: Path, position: int, temp: Path) -> Path:
        """img2pdf 只吃 JPEG/PNG；webp 必须转。已经是 jpg 的直接复用。"""
        if source.suffix.lower() in (".jpg", ".jpeg"):
            return source
        from PIL import Image

        target = temp / f"{position:05d}.jpg"
        with Image.open(source) as image:
            if image.mode in ("RGBA", "LA", "P"):
                background = Image.new("RGB", image.size, "white")
                converted = image.convert("RGBA")
                background.paste(converted, mask=converted.split()[-1])
                image = background
            else:
                image = image.convert("RGB")
            image.save(target, "JPEG", quality=self.settings.jpeg_quality, optimize=True)
        return target

    @staticmethod
    def _cleanup(path: Path) -> None:
        import shutil

        shutil.rmtree(path, ignore_errors=True)

    # ---------------- 信息页 / 封面 ----------------
    def make_cover_image(self, text: str, cover_path: Path):
        """用系统 CJK 字体生成信息封面；找不到字体时放弃封面。"""
        title_font = _find_cjk_font(54)
        body_font = _find_cjk_font(30)
        if title_font is None or body_font is None:
            logger.warning("未找到中文字体，跳过 PDF 信息封面")
            return None
        try:
            from PIL import Image, ImageDraw

            width, height = 1240, 1754
            margin = 80
            image = Image.new("RGB", (width, height), "#f7f5f0")
            draw = ImageDraw.Draw(image)
            max_width = width - margin * 2

            def wrap_line(line: str, font):
                if not line:
                    return [""]
                result = []
                current = ""
                for char in line:
                    if draw.textlength(current + char, font=font) <= max_width:
                        current += char
                    else:
                        result.append(current)
                        current = char
                result.append(current)
                return result

            rendered = []
            for line_index, line in enumerate(str(text).splitlines()):
                font = title_font if line_index == 0 else body_font
                for wrapped in wrap_line(line, font):
                    rendered.append((wrapped, font))

            y = margin
            for line, font in rendered:
                if y + font.size > height - margin:
                    break
                draw.text((margin, y), line, font=font, fill=(25, 25, 25))
                y += font.size + (18 if font is title_font else 12)
                if font is title_font and y < height:
                    draw.line((margin, y - 8, width - margin, y - 8), fill=(180, 180, 180), width=2)
                    y += 12

            image.save(cover_path, "JPEG", quality=92)
            return cover_path
        except Exception as exc:
            logger.warning(f"生成 PDF 封面失败：{exc}")
            return None

    def info_text(self, comic, entries) -> str:
        """PDF 封面 / ZIP 内 漫画信息.txt 的文本。"""
        first, last = entries[0][0], entries[-1][0]
        label = (
            f"P{first.index:03d}"
            if first.index == last.index
            else f"P{first.index:03d}-P{last.index:03d}"
        )
        if first.partial:
            label += f"（第{first.start}-{first.end}页）"
        return (
            f"{comic.title}\n"
            f"作者：{comic.author or '未知'}\n"
            f"状态：{comic.status or '未知'}\n"
            f"范围：{label}\n"
            f"话数：{comic.chapter_count}\n"
            f"来源：MW{comic.id}\n"
            f"更新：{comic.update_time or '未知'}\n"
        )

    # ---------------- PDF ----------------
    def build_pdf(self, entries, output_path: Path, comic,
                  source_dirs=None, metadata=None, cover_text=None):
        """把 [(unit, folder, images)] 合成一个 PDF；无可用图片返回 None。"""
        if source_dirs and self.output_fresh(output_path, source_dirs):
            return output_path
        pages = [image for _unit, _folder, images in entries for image in images]
        if not pages:
            return None

        temp = self._temp_dir("pdf")
        temp_out = self._output_temp(output_path)
        cover_path = None
        try:
            jpgs = [self._to_jpeg(path, index, temp) for index, path in enumerate(pages)]
            if cover_text:
                cover_path = temp / "cover.jpg"
                if not self.make_cover_image(cover_text, cover_path):
                    cover_path = None
                if cover_path is not None:
                    jpgs = [cover_path] + jpgs

            metadata = metadata or {}
            try:
                import img2pdf
            except ImportError:
                img2pdf = None
            if img2pdf is not None:
                # img2pdf 对 keywords 会做 ",".join()：必须传 list，
                # 传已 join 的字符串会按字符拆开（BUG-011：`韩,漫,,,`）。
                kwargs = {}
                for key in ("title", "author", "subject"):
                    if metadata.get(key):
                        kwargs[key] = str(metadata[key])
                keywords = metadata.get("keywords")
                if keywords:
                    if isinstance(keywords, str):
                        # 兼容旧调用：把分隔符还原成 list
                        parts = [
                            item.strip()
                            for item in keywords.replace("、", ",").split(",")
                        ]
                        keywords = [item for item in parts if item]
                    else:
                        keywords = [str(item) for item in keywords if str(item).strip()]
                    if keywords:
                        kwargs["keywords"] = keywords
                try:
                    with temp_out.open("wb") as handle:
                        img2pdf.convert([str(path) for path in jpgs], outputstream=handle, **kwargs)
                except TypeError:
                    temp_out.write_bytes(
                        img2pdf.convert([str(path) for path in jpgs], **kwargs)
                    )
                except Exception as exc:
                    logger.warning(f"img2pdf 合成失败，回退 Pillow：{exc}")
                else:
                    return self._publish(temp_out, output_path)

            from PIL import Image

            opened = []
            try:
                for path in jpgs:
                    try:
                        opened.append(Image.open(path).convert("RGB"))
                    except Exception:
                        continue
                if not opened:
                    return None
                first, rest = opened[0], opened[1:]
                first.save(temp_out, "PDF", save_all=True, append_images=rest, resolution=150)
                return self._publish(temp_out, output_path)
            finally:
                for image in opened:
                    try:
                        image.close()
                    except Exception:
                        pass
        finally:
            try:
                temp_out.unlink(missing_ok=True)
            except OSError:
                pass
            self._cleanup(temp)

    # ---------------- ZIP ----------------
    def build_zip(self, entries, output_path: Path, source_dirs=None, info_text=None):
        """entries: [(images, 压缩包内目录名或 None)]；无图片返回 None。"""
        if source_dirs and self.output_fresh(output_path, source_dirs):
            return output_path
        if not any(images for images, _ in entries):
            return None
        temp_out = self._output_temp(output_path)
        try:
            with zipfile.ZipFile(temp_out, "w", zipfile.ZIP_DEFLATED) as archive:
                for images, arc_dir in entries:
                    for image in images:
                        arc_name = f"{arc_dir}/{image.name}" if arc_dir else image.name
                        archive.write(image, arc_name)
                if info_text:
                    archive.writestr("漫画信息.txt", str(info_text).encode("utf-8"))
            return self._publish(temp_out, output_path)
        except Exception:
            try:
                temp_out.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    # ---------------- 命名 ----------------
    @staticmethod
    def format_position_token(indexes) -> str:
        """把话序号格式化为 P031-P035 / P031,P035,P040。"""
        from .selection import format_index_ranges

        parts = []
        for token in format_index_ranges(indexes).split(","):
            if not token:
                continue
            if "-" in token:
                start, end = token.split("-", 1)
                parts.append(f"P{int(start):03d}-P{int(end):03d}")
            else:
                parts.append(f"P{int(token):03d}")
        return ",".join(parts) or "P000"

    def chapter_file_stem(self, comic, unit) -> str:
        """单话文件：MW{书号}_P{话:03d}。"""
        return f"MW{comic.id}_P{unit.index:03d}"

    def group_file_stem(self, comic, indexes) -> str:
        """多话合并文件：MW{书号}_P031-P035 / P031,P035。"""
        return f"MW{comic.id}_{self.format_position_token(indexes)}"

    def file_stem_for_entries(self, comic, entries) -> str:
        """按页段生成文件名；页段后缀 _p起始-结束，话序号用 P。"""
        if len(entries) == 1:
            unit = entries[0][0]
            stem = self.chapter_file_stem(comic, unit)
            if unit.partial:
                stem += f"_p{unit.start:03d}-{unit.end:03d}"
            return stem

        indexes = {unit.index for unit, _folder, _images in entries}
        if len(indexes) == 1:
            stem = self.chapter_file_stem(comic, entries[0][0])
            for unit, _folder, _images in entries:
                if unit.partial:
                    stem += f"_p{unit.start:03d}-{unit.end:03d}"
            return stem

        stem = self.group_file_stem(comic, indexes)
        partials = [unit for unit, _folder, _images in entries if unit.partial]
        if len(partials) == 1:
            unit = partials[0]
            stem += f"_p{unit.start:03d}-{unit.end:03d}"
        else:
            for unit, _folder, _images in entries:
                if unit.partial:
                    stem += f"_P{unit.index:03d}p{unit.start:03d}-{unit.end:03d}"
        return stem

    @staticmethod
    def zip_arc_dir(unit) -> str:
        """ZIP 内话目录：P{章节id}_第{话序号}话（页段再加 _p起始-结束）。

        章节 id 来自站点解析，正常是数字；这里仍做一次非法字符清洗，
        不依赖 zipfile 对 `../` 的归一化行为。
        """
        chapter_id = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", str(unit.chapter.id)).strip(" .")
        chapter_id = chapter_id.replace("..", "_")[:40] or "unknown"
        arc_dir = f"P{chapter_id}_第{int(unit.index)}话"
        if unit.partial:
            arc_dir += f"_p{unit.start:03d}-{unit.end:03d}"
        return arc_dir

    @staticmethod
    def safe_stem(stem: str, limit: int = 120) -> str:
        """Windows 文件名兜底：去掉非法字符并限长。"""
        cleaned = re.sub(r'[\\/:*?"<>|]+', "_", stem).strip(" .")
        return cleaned[:limit] or "MW"

