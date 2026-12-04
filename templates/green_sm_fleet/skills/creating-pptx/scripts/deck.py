"""Dựng deck PowerPoint 16:9 bằng python-pptx cho skill `creating-pptx` (chạy trong sandbox_run).

Dùng:
    import sys; sys.path.insert(0, "/work/skills/creating-pptx/scripts")
    from deck import Deck, file_name, summarize
    deck = Deck()                       # font/accent trung tính; theo brand/mẫu của requester khi có: Deck(font=..., accent=...)
    deck.title_slide("Báo cáo tuần", "<mốc dữ liệu>")
    deck.bullets_slide("Kết luận chính của slide", ["...", ("dòng phụ", 1)])
    deck.table_slide("Mục A cao nhất tuần này", ["Mã", "Số lượng (đơn vị)"], rows)
    deck.chart_slide("Thông điệp của biểu đồ", "/work/bieu-do.png")
    deck.sources_slide(data_as_of="<mốc dữ liệu>", sources=["..."], status="Dự thảo")
    path = deck.save(file_name("Trinh-bay", "khu-vuc-1", start, end))   # start/end yyyy-mm-dd; bỏ cả hai nếu không cần
    print(deck.warnings, summarize(path))

Định dạng số/ngày trong bảng theo `Deck(locale=...)`: tên trong `LOCALES` ("vi" mặc định: 1.234,5 và dd/mm/yyyy;
"en": 1,234.5 và mm/dd/yyyy) hoặc dict ghi đè từng khóa (`thousands`, `decimal`, `date`, `datetime`).
"""

from __future__ import annotations

import json
import numbers
import os
import re
import unicodedata
from datetime import date, datetime
from typing import Any, Sequence

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

__all__ = ["Deck", "file_name", "summarize", "get_locale", "LOCALES", "MAX_BULLETS", "MAX_TABLE_COLS",
           "MAX_TABLE_ROWS"]

MAX_BULLETS = 6
MAX_TABLE_COLS = 8
MAX_TABLE_ROWS = 12
MAX_BULLET_CHARS = 110
SOURCES_TITLE = "Nguồn và giả định"
DEFAULT_STATUS = "Dự thảo"
CONFIRMED_STATUS = "Đã xác nhận"
LOCALES: dict[str, dict[str, str]] = {
    "vi": {"thousands": ".", "decimal": ",", "date": "%d/%m/%Y", "datetime": "%H:%M %d/%m/%Y"},
    "en": {"thousands": ",", "decimal": ".", "date": "%m/%d/%Y", "datetime": "%m/%d/%Y %H:%M"},
}

SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)
MARGIN = Inches(0.6)
TITLE_TOP = Inches(0.4)
TITLE_H = Inches(1.1)
BODY_TOP = Inches(1.7)
BODY_H = SLIDE_H - BODY_TOP - Inches(0.5)
CONTENT_W = SLIDE_W - 2 * MARGIN

# Bố cục của template mặc định python-pptx.
LAYOUT_TITLE, LAYOUT_CONTENT, LAYOUT_TITLE_ONLY = 0, 1, 5
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.pptx$")


def get_locale(locale: str | dict[str, str] = "vi") -> dict[str, str]:
    """Tên locale trong `LOCALES`, hoặc dict ghi đè từng khóa trên nền "vi"; trả về dict đủ 4 khóa."""
    if isinstance(locale, str):
        if locale not in LOCALES:
            raise ValueError(f"locale không có: {locale!r} (có {sorted(LOCALES)}; hoặc truyền dict)")
        return LOCALES[locale]
    return {**LOCALES["vi"], **locale}


def _format_cell(value: Any, locale: str | dict[str, str] = "vi") -> str:
    loc = get_locale(locale)
    if isinstance(value, datetime):
        return value.strftime(loc["datetime"])
    if isinstance(value, date):
        return value.strftime(loc["date"])
    if isinstance(value, numbers.Number) and not isinstance(value, bool):
        decimals = 0 if float(value).is_integer() else 2
        text = f"{float(value):,.{decimals}f}"
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text.replace(",", "\0").replace(".", loc["decimal"]).replace("\0", loc["thousands"])
    return "" if value is None else str(value)


def _is_number(value: Any) -> bool:
    return isinstance(value, numbers.Number) and not isinstance(value, bool)


class Deck:
    """Deck 16:9, font thống nhất. Mỗi hàm thêm một slide và trả về slide đó; cảnh báo bố cục gom vào `warnings`."""

    def __init__(self, *, font: str = "Calibri", accent: str = "1F4E79",
                 locale: str | dict[str, str] = "vi") -> None:
        """`font`, `accent` (hex không `#`) là style trung tính mặc định; theo brand/mẫu của requester khi có.
        `locale` quyết định định dạng số/ngày trong bảng."""
        self.locale = get_locale(locale)
        self.prs = Presentation()
        self.prs.slide_width = SLIDE_W
        self.prs.slide_height = SLIDE_H
        self.font = font
        self.accent = RGBColor.from_string(accent)
        self.warnings: list[str] = []

    # ---- phần chung -------------------------------------------------------------------------------------------
    def _style_frame(self, frame: Any, size: int, *, bold: bool = False, color: RGBColor | None = None) -> None:
        for paragraph in frame.paragraphs:
            for run in paragraph.runs:
                run.font.name = self.font
                run.font.size = Pt(size)
                run.font.bold = bold
                if color is not None:
                    run.font.color.rgb = color

    def _place_title(self, slide: Any, text: str, *, size: int = 30) -> None:
        title = slide.shapes.title
        title.left, title.top, title.width, title.height = MARGIN, TITLE_TOP, CONTENT_W, TITLE_H
        title.text = text
        frame = title.text_frame
        frame.word_wrap = True
        frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        for paragraph in frame.paragraphs:
            paragraph.alignment = PP_ALIGN.LEFT
        self._style_frame(frame, size, bold=True, color=self.accent)
        if len(text) > 80:
            self.warnings.append(f"slide {len(self.prs.slides)}: tiêu đề dài {len(text)} ký tự (nên ≤ 80)")

    def _notes(self, slide: Any, notes: str | None) -> None:
        if notes:
            slide.notes_slide.notes_text_frame.text = notes

    # ---- các loại slide ---------------------------------------------------------------------------------------
    def title_slide(self, title: str, subtitle: str | None = None, *, notes: str | None = None) -> Any:
        slide = self.prs.slides.add_slide(self.prs.slide_layouts[LAYOUT_TITLE])
        heading, sub = slide.shapes.title, slide.placeholders[1]
        heading.left, heading.top, heading.width, heading.height = MARGIN, Inches(2.2), CONTENT_W, Inches(1.6)
        heading.text = title
        heading.text_frame.word_wrap = True
        self._style_frame(heading.text_frame, 40, bold=True, color=self.accent)
        sub.left, sub.top, sub.width, sub.height = MARGIN, Inches(4.0), CONTENT_W, Inches(1.0)
        if subtitle:
            sub.text = subtitle
            self._style_frame(sub.text_frame, 20)
        else:
            sub._element.getparent().remove(sub._element)
        self._notes(slide, notes)
        return slide

    def bullets_slide(self, title: str, bullets: Sequence[str | tuple[str, int]], *,
                      notes: str | None = None) -> Any:
        """Tiêu đề nói kết luận; tối đa 6 dòng; mục là chuỗi hoặc (chuỗi, cấp) với cấp 0–1."""
        if not bullets:
            raise ValueError("bullets_slide cần ít nhất một dòng")
        if len(bullets) > MAX_BULLETS:
            raise ValueError(f"tối đa {MAX_BULLETS} dòng mỗi slide (đang có {len(bullets)}): tách slide hoặc rút gọn")
        slide = self.prs.slides.add_slide(self.prs.slide_layouts[LAYOUT_CONTENT])
        self._place_title(slide, title)
        body = slide.placeholders[1]
        body.left, body.top, body.width, body.height = MARGIN, BODY_TOP, CONTENT_W, BODY_H
        frame = body.text_frame
        frame.word_wrap = True
        for index, item in enumerate(bullets):
            text, level = (item, 0) if isinstance(item, str) else item
            paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
            paragraph.text = text
            paragraph.level = max(0, min(int(level), 1))
            paragraph.space_after = Pt(8)
            for run in paragraph.runs:
                run.font.name = self.font
                run.font.size = Pt(22 if paragraph.level == 0 else 18)
            if len(text) > MAX_BULLET_CHARS:
                self.warnings.append(f"slide {len(self.prs.slides)}: dòng dài {len(text)} ký tự (nên ≤ "
                                     f"{MAX_BULLET_CHARS}); đưa giải thích vào notes")
        self._notes(slide, notes)
        return slide

    def table_slide(self, title: str, header: Sequence[str], rows: Sequence[Sequence[Any]], *,
                    notes: str | None = None, font_size: int = 14) -> Any:
        """Bảng ≤ 8 cột; > 12 dòng thì cảnh báo (tách slide hoặc để bảng đầy đủ trong file Excel)."""
        cols = len(header)
        if cols > MAX_TABLE_COLS:
            raise ValueError(f"tối đa {MAX_TABLE_COLS} cột (đang có {cols}): bỏ cột phụ hoặc tách bảng")
        for index, row in enumerate(rows):
            if len(row) != cols:
                raise ValueError(f"dòng {index} có {len(row)} ô, header có {cols} cột")
        if len(rows) > MAX_TABLE_ROWS:
            self.warnings.append(f"slide {len(self.prs.slides) + 1}: bảng {len(rows)} dòng (nên ≤ {MAX_TABLE_ROWS})")
        numeric = {c for c in range(cols)
                   if any(row[c] not in (None, "") for row in rows)
                   and all(_is_number(row[c]) for row in rows if row[c] not in (None, ""))}
        slide = self.prs.slides.add_slide(self.prs.slide_layouts[LAYOUT_TITLE_ONLY])
        self._place_title(slide, title)
        row_h = Inches(0.45)
        height = Emu(int(row_h) * (len(rows) + 1))
        shape = slide.shapes.add_table(len(rows) + 1, cols, MARGIN, BODY_TOP, CONTENT_W, height)
        table = shape.table
        for c, text in enumerate(header):
            cell = table.cell(0, c)
            cell.text = str(text)
            self._style_frame(cell.text_frame, font_size, bold=True)
            cell.text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT if c in numeric else PP_ALIGN.LEFT
        for r, row in enumerate(rows, start=1):
            for c, value in enumerate(row):
                cell = table.cell(r, c)
                cell.text = _format_cell(value, self.locale)
                self._style_frame(cell.text_frame, font_size)
                cell.text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT if c in numeric else PP_ALIGN.LEFT
        self._notes(slide, notes)
        return slide

    def chart_slide(self, title: str, image_path: str, *, caption: str | None = None,
                    notes: str | None = None) -> Any:
        """Ảnh biểu đồ PNG (vẽ bằng matplotlib, `fig.savefig(path, dpi=200, bbox_inches="tight")`), co vừa khung
        nội dung, giữ tỉ lệ, căn giữa."""
        from PIL import Image

        with Image.open(image_path) as image:
            px_w, px_h = image.size
        caption_h = Inches(0.5) if caption else 0
        box_w, box_h = CONTENT_W, BODY_H - caption_h
        scale = min(box_w / px_w, box_h / px_h)
        width, height = int(px_w * scale), int(px_h * scale)
        slide = self.prs.slides.add_slide(self.prs.slide_layouts[LAYOUT_TITLE_ONLY])
        self._place_title(slide, title)
        left = MARGIN + (box_w - width) // 2
        slide.shapes.add_picture(image_path, left, BODY_TOP, width=width, height=height)
        if caption:
            box = slide.shapes.add_textbox(MARGIN, BODY_TOP + height + Inches(0.1), CONTENT_W, Inches(0.4))
            box.text_frame.text = caption
            box.text_frame.word_wrap = True
            self._style_frame(box.text_frame, 14, color=RGBColor(0x59, 0x59, 0x59))
        self._notes(slide, notes)
        return slide

    def sources_slide(self, *, data_as_of: str, sources: Sequence[str], assumptions: Sequence[str] = (),
                      unverified: Sequence[str] = (), status: str = DEFAULT_STATUS,
                      title: str = SOURCES_TITLE) -> Any:
        """Slide cuối (mặc định "Nguồn và giả định"): mốc dữ liệu, nguồn, giả định, phần chưa xác minh, trạng thái bản.
        `status` là chữ bất kỳ không rỗng (mặc định "Dự thảo"); riêng "Đã xác nhận" bị từ chối khi còn phần chưa xác minh."""
        if not status or not status.strip():
            raise ValueError("status không được rỗng")
        if unverified and status == CONFIRMED_STATUS:
            raise ValueError("còn phần chưa xác minh thì trạng thái không thể là Đã xác nhận")
        if not sources:
            raise ValueError("cần ít nhất một nguồn đã dùng")
        slide = self.prs.slides.add_slide(self.prs.slide_layouts[LAYOUT_TITLE_ONLY])
        self._place_title(slide, title)
        box = slide.shapes.add_textbox(MARGIN, BODY_TOP, CONTENT_W, BODY_H)
        frame = box.text_frame
        frame.word_wrap = True
        lines = [("Mốc dữ liệu", data_as_of), ("Nguồn đã dùng", "; ".join(sources)),
                 ("Giả định", "; ".join(assumptions) or "Không có"),
                 ("Phần chưa xác minh", "; ".join(unverified) or "Không có"), ("Trạng thái", status)]
        for index, (label, value) in enumerate(lines):
            paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
            paragraph.space_after = Pt(10)
            head = paragraph.add_run()
            head.text = f"{label}: "
            head.font.bold = True
            tail = paragraph.add_run()
            tail.text = value
            for run in (head, tail):
                run.font.name = self.font
                run.font.size = Pt(16)
        self._notes(slide, None)
        return slide

    def save(self, name_or_path: str, *, directory: str = "/work") -> str:
        """Lưu vào `/work/<ten-file>.pptx` (tên ASCII, không dấu/khoảng trắng); trả về đường dẫn."""
        name = os.path.basename(name_or_path)
        if not _SAFE_NAME.match(name):
            raise ValueError(f"tên file phải ASCII, không khoảng trắng, đuôi .pptx: {name!r} (dùng file_name(...))")
        path = os.path.join(directory, name) if os.path.dirname(name_or_path) == "" else name_or_path
        self.prs.save(path)
        return path


def _ascii_slug(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^A-Za-z0-9.-]+", "-", text).strip("-.")
    return re.sub(r"-{2,}", "-", text)


def file_name(kind: str, scope: str, start: str | None = None, end: str | None = None, ext: str = "pptx") -> str:
    """Tên file ASCII `<Loai>_<pham-vi>_<tu-ngay>_<den-ngay>.<ext>` (ngày yyyy-mm-dd); không truyền ngày (cả `start`
    và `end`) thì `<Loai>_<pham-vi>.<ext>`."""
    if (start is None) != (end is None):
        raise ValueError("truyền cả start và end, hoặc bỏ cả hai")
    parts = [_ascii_slug(kind), _ascii_slug(scope).lower()]
    for value in (start, end):
        if value is None:
            continue
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError(f"ngày phải dạng yyyy-mm-dd: {value!r}")
        parts.append(value)
    return f"{'_'.join(parts)}.{ext.lstrip('.')}"


def summarize(path: str) -> dict[str, Any]:
    """Mở lại file để kiểm tra: khổ slide, số slide, tiêu đề, số dòng chữ, bảng/ảnh, shape tràn khung."""
    prs = Presentation(path)
    slides = []
    out_of_bounds = []
    for number, slide in enumerate(prs.slides, start=1):
        title = slide.shapes.title.text if slide.shapes.title is not None else ""
        kinds = []
        lines = 0
        for shape in slide.shapes:
            if shape.has_text_frame and shape != slide.shapes.title:
                lines += sum(1 for p in shape.text_frame.paragraphs if p.text.strip())
            if getattr(shape, "has_table", False) and shape.has_table:
                kinds.append("table")
            if shape.shape_type == 13:  # MSO_SHAPE_TYPE.PICTURE
                kinds.append("picture")
            if None not in (shape.left, shape.top, shape.width, shape.height) and (
                    shape.left < 0 or shape.top < 0 or shape.left + shape.width > prs.slide_width
                    or shape.top + shape.height > prs.slide_height):
                out_of_bounds.append(f"slide {number}: {shape.name}")
        slides.append({"title": title, "text_lines": lines, "kinds": kinds})
    return {
        "file": os.path.basename(path),
        "aspect": round(prs.slide_width / prs.slide_height, 3),
        "slide_count": len(slides),
        "slides": slides,
        "out_of_bounds": out_of_bounds,
    }


if __name__ == "__main__":  # python3 deck.py /work/file.pptx → in tóm tắt
    import sys

    print(json.dumps(summarize(sys.argv[1]), ensure_ascii=False, indent=2))
