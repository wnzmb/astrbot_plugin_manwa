"""打包：webp→JPEG 转换、PDF 按页分册、ZIP 按话数+页数合并。"""

from __future__ import annotations

import time
import zipfile
from pathlib import Path

from astrbot.api import logger


def _find_cjk_font() -> str | None:
    candidates = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\simsun.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ]
    for path in candidates:
        if Path(path).exists():
            return path
    return None


class PackagingService:
    def __init__(self, settings, cache):
        self.settings = settings
        self.cache = cache

    # ---------------- 公共 ----------------
    def _temp_dir(self, kind: str) -> Path:
        path = self.settings.zip_dir / f".tmp_{kind}_{int(time.time() * 1000)}"
        path.mkdir(parents=True, exist_ok=True)
        return path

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

    def _info_page(self, comic, label: str, temp: Path) -> Path | None:
        font_path = _find_cjk_font()
        if not font_path or not self.settings.include_info_page:
            return None
        try:
            from PIL import Image, ImageDraw, ImageFont

            width, height = 1240, 1754
            canvas = Image.new("RGB", (width, height), "#f7f5f0")
            draw = ImageDraw.Draw(canvas)
            title_font = ImageFont.truetype(font_path, 64)
            body_font = ImageFont.truetype(font_path, 40)
            y = 220
            draw.text((100, y), comic.title[:22], fill="#1a1a1a", font=title_font)
            y += 130
            lines = [
                f"作者：{comic.author or '未知'}",
                f"状态：{comic.status or '未知'}",
                f"范围：{label}",
                f"话数：{comic.chapter_count}",
                f"来源：/book/{comic.id}",
                f"更新：{comic.update_time or '未知'}",
            ]
            for line in lines:
                draw.text((100, y), line, fill="#333333", font=body_font)
                y += 74
            if comic.description:
                y += 30
                desc = comic.description[:120]
                draw.text((100, y), desc, fill="#555555", font=body_font)
            target = temp / "info.jpg"
            canvas.save(target, "JPEG", quality=90)
            return target
        except Exception as exc:
            logger.debug(f"生成 PDF 信息页失败，已跳过：{exc}")
            return None

    # ---------------- PDF ----------------
    def build_pdf(self, comic, items: list[dict]) -> list[Path]:
        """items: [{chapter, files, label}]，已按页段裁好。"""
        pages: list[tuple] = []
        for item in items:
            for file in item["files"]:
                pages.append((item["chapter"], file))
        if not pages:
            raise ValueError("没有可打包的图片")

        temp = self._temp_dir("pdf")
        outputs: list[Path] = []
        try:
            jpgs = [self._to_jpeg(path, index, temp) for index, (_chapter, path) in enumerate(pages)]
            limit = max(10, self.settings.pdf_page_limit)
            volume_count = (len(jpgs) + limit - 1) // limit
            for volume_index in range(volume_count):
                start = volume_index * limit
                end = min(start + limit, len(jpgs))
                first_chapter = pages[start][0]
                last_chapter = pages[end - 1][0]
                label = f"P{first_chapter.index:03d}-P{last_chapter.index:03d}"
                suffix = f"_{volume_index + 1}" if volume_count > 1 else ""
                output = self.settings.zip_dir / f"MW{comic.id}_{label}{suffix}.pdf"
                info = self._info_page(comic, label, temp)
                files = list(jpgs[start:end])
                if info is not None:
                    files.insert(0, info)
                self._write_pdf(files, output)
                outputs.append(output)
            return outputs
        finally:
            self._cleanup(temp)

    def _write_pdf(self, files: list[Path], output: Path) -> None:
        try:
            import img2pdf

            with open(output, "wb") as handle:
                img2pdf.convert([str(path) for path in files], outputstream=handle)
            return
        except ImportError:
            pass
        except Exception as exc:
            logger.debug(f"img2pdf 失败，回退 Pillow：{exc}")

        from PIL import Image

        opened = []
        try:
            for path in files:
                opened.append(Image.open(path).convert("RGB"))
            first, rest = opened[0], opened[1:]
            first.save(output, "PDF", save_all=True, append_images=rest, resolution=150)
        finally:
            for image in opened:
                try:
                    image.close()
                except Exception:
                    pass

    # ---------------- ZIP ----------------
    def build_zip(self, comic, items: list[dict]) -> list[Path]:
        """items: [{chapter, files, label}]，按 zip_group_size / zip_page_limit 分组。"""
        if not items:
            raise ValueError("没有可打包的图片")

        groups: list[list[dict]] = []
        current: list[dict] = []
        pages = 0
        for item in items:
            count = len(item["files"])
            reached_pages = (
                self.settings.zip_page_limit > 0
                and pages + count > self.settings.zip_page_limit
            )
            if current and (
                len(current) >= self.settings.zip_group_size or reached_pages
            ):
                groups.append(current)
                current = []
                pages = 0
            current.append(item)
            pages += count
        if current:
            groups.append(current)

        outputs: list[Path] = []
        for group in groups:
            first = group[0]["chapter"]
            last = group[-1]["chapter"]
            label = f"P{first.index:03d}-P{last.index:03d}"
            output = self.settings.zip_dir / f"MW{comic.id}_{label}.zip"
            with zipfile.ZipFile(output, "w", zipfile.ZIP_STORED) as archive:
                if self.settings.include_info_page:
                    text = (
                        f"标题：{comic.title}\n"
                        f"作者：{comic.author}\n"
                        f"书号：{comic.id}\n"
                        f"范围：{label}\n"
                        f"更新时间：{comic.update_time}\n"
                    )
                    archive.writestr("漫画信息.txt", text.encode("utf-8"))
                for item in group:
                    chapter = item["chapter"]
                    folder = f"P{chapter.id}_第{chapter.index}话"
                    for position, file in enumerate(item["files"], start=1):
                        name = f"{position:03d}{file.suffix.lower()}"
                        archive.write(file, f"{folder}/{name}")
            outputs.append(output)
        return outputs

    @staticmethod
    def _cleanup(path: Path) -> None:
        import shutil

        shutil.rmtree(path, ignore_errors=True)
