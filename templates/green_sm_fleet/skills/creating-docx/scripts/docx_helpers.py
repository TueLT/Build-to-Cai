"""Helper python-docx cho skill `creating-docx` (chạy trong sandbox_run).

Phỏng theo hướng dẫn của skill `doc` trong github.com/openai/skills (Apache-2.0), đã sửa đổi: code viết mới cho cAI.

Dùng:
    import sys; sys.path.insert(0, "/work/skills/creating-docx/scripts")
    from docx_helpers import *
    doc = new_document("Báo cáo tuần đội xe")
    add_paragraph(doc, "Kết luận: ...", bold=True)
    add_heading(doc, "1. Số liệu chính", level=1)
    add_table(doc, ["Mã xe", "Quãng đường (km)"], [["XE-001", 182.5]])
    add_sources_section(doc, data_as_of="06:10 ngày 08/09/2026", sources=["..."], status="Dự thảo")
    path = save(doc, file_name("Bao-cao", "doi-xe", "2026-09-01", "2026-09-07", "docx"))
    print(summarize(path))
"""

from __future__ import annotations

import json
import numbers
import os
import re
import unicodedata
from datetime import date, datetime
from typing import Any, Iterable, Sequence

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

__all__ = [
    "new_document", "add_heading", "add_paragraph", "add_bullets", "add_table", "add_sources_section",
    "format_number", "file_name", "save", "summarize",
]

SOURCES_HEADING = "Nguồn và giả định"
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.docx$")


def new_document(title: str | None = None, *, font: str = "Calibri", size_pt: float = 11) -> Any:
    """Tài liệu mới với font thống nhất cho thân bài và heading; `title` (nếu có) là heading cấp 0 (style Title)."""
    doc = Document()
    for style_name in ("Normal", "List Bullet", "List Number", "Title", "Heading 1", "Heading 2", "Heading 3"):
        style = doc.styles[style_name]
        style.font.name = font
        rpr = style.element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            rfonts = OxmlElement("w:rFonts")
            rpr.append(rfonts)
        for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            rfonts.set(qn(attr), font)
        for theme_attr in ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme", "w:eastAsiaTheme"):
            rfonts.attrib.pop(qn(theme_attr), None)
    doc.styles["Normal"].font.size = Pt(size_pt)
    if title:
        doc.add_heading(title, level=0)
        doc.core_properties.title = title
    return doc


def add_heading(doc: Any, text: str, level: int = 1) -> Any:
    """Heading cấp 1–3 (style Heading n) để tài liệu có mục lục/điều hướng."""
    if not 1 <= level <= 3:
        raise ValueError("level phải từ 1 đến 3 (cấp 0 là tiêu đề, đặt qua new_document)")
    return doc.add_heading(text, level=level)


def add_paragraph(doc: Any, text: str, *, bold: bool = False, italic: bool = False,
                  align: str | None = None) -> Any:
    """Đoạn văn thường; `align` là None/"left"/"center"/"right"/"justify"."""
    paragraph = doc.add_paragraph()
    run = paragraph.add_run(text)
    run.bold = bold
    run.italic = italic
    if align:
        paragraph.alignment = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER,
                               "right": WD_ALIGN_PARAGRAPH.RIGHT, "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}[align]
    return paragraph


def add_bullets(doc: Any, items: Iterable[str | tuple[str, int]], *, numbered: bool = False) -> list[Any]:
    """Danh sách gạch đầu dòng (hoặc đánh số). Mục là chuỗi, hoặc (chuỗi, cấp) với cấp 0–2 cho dòng phụ."""
    base = "List Number" if numbered else "List Bullet"
    paragraphs = []
    for item in items:
        text, level = (item, 0) if isinstance(item, str) else item
        style = base if level == 0 else f"{base} {min(level, 2) + 1}"
        paragraphs.append(doc.add_paragraph(text, style=style))
    return paragraphs


def format_number(value: Any, decimals: int | None = None, *, thousands: str = ".", decimal: str = ",") -> str:
    """Số → chuỗi kiểu Việt Nam (1.234,5). `decimals=None`: số nguyên giữ nguyên, số thực tối đa 2 chữ số lẻ."""
    if isinstance(value, bool) or not isinstance(value, numbers.Number):
        return "" if value is None else str(value)
    trim = decimals is None
    if decimals is None:
        decimals = 0 if isinstance(value, numbers.Integral) or float(value).is_integer() else 2
    text = f"{float(value):,.{decimals}f}"
    if trim and "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(",", "\0").replace(".", decimal).replace("\0", thousands)


def _cell_text(value: Any, decimals: int | None) -> str:
    if isinstance(value, datetime):
        return value.strftime("%H:%M %d/%m/%Y")
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    if isinstance(value, numbers.Number) and not isinstance(value, bool):
        return format_number(value, decimals)
    return "" if value is None else str(value)


def _repeat_header(row: Any) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    flag = OxmlElement("w:tblHeader")
    flag.set(qn("w:val"), "true")
    tr_pr.append(flag)


def add_table(doc: Any, header: Sequence[str], rows: Sequence[Sequence[Any]], *,
              numeric_cols: Iterable[int] | None = None, decimals: int | None = None,
              style: str = "Table Grid", caption: str | None = None) -> Any:
    """Bảng từ header + rows. Cột số (tự nhận khi mọi ô có giá trị là số, hoặc khai `numeric_cols` theo chỉ số 0)
    căn phải và định dạng kiểu Việt Nam; ngày thành dd/mm/yyyy. Header đậm, lặp lại khi bảng sang trang."""
    width = len(header)
    for index, row in enumerate(rows):
        if len(row) != width:
            raise ValueError(f"dòng {index} có {len(row)} ô, header có {width} cột")
    if numeric_cols is None:
        numeric = set()
        for col in range(width):
            values = [row[col] for row in rows if row[col] not in (None, "")]
            if values and all(isinstance(v, numbers.Number) and not isinstance(v, bool) for v in values):
                numeric.add(col)
    else:
        numeric = set(numeric_cols)
    if caption:
        add_paragraph(doc, caption, italic=True)
    table = doc.add_table(rows=1, cols=width)
    table.style = style
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for col, title in enumerate(header):
        cell = table.rows[0].cells[col]
        cell.text = ""
        run = cell.paragraphs[0].add_run(str(title))
        run.bold = True
        if col in numeric:
            cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _repeat_header(table.rows[0])
    for row in rows:
        cells = table.add_row().cells
        for col, value in enumerate(row):
            cells[col].text = _cell_text(value, decimals)
            if col in numeric:
                cells[col].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
    doc.add_paragraph()
    return table


def add_sources_section(doc: Any, *, data_as_of: str, sources: Sequence[str], assumptions: Sequence[str] = (),
                        unverified: Sequence[str] = (), status: str = "Dự thảo") -> None:
    """Phần cuối "Nguồn và giả định": mốc dữ liệu, nguồn, giả định, phần chưa xác minh, trạng thái bản."""
    if status not in ("Dự thảo", "Đã xác nhận"):
        raise ValueError('status phải là "Dự thảo" hoặc "Đã xác nhận"')
    if unverified and status == "Đã xác nhận":
        raise ValueError("còn phần chưa xác minh thì trạng thái phải là Dự thảo")
    if not sources:
        raise ValueError("cần ít nhất một nguồn đã dùng")
    add_heading(doc, SOURCES_HEADING, level=1)
    for label, values in (("Nguồn đã dùng", sources), ("Giả định", assumptions),
                          ("Phần chưa xác minh", unverified)):
        paragraph = doc.add_paragraph()
        paragraph.add_run(f"{label}:").bold = True
        add_bullets(doc, list(values) or ["Không có"])
    for label, value in (("Mốc dữ liệu", data_as_of), ("Trạng thái", status)):
        paragraph = doc.add_paragraph()
        paragraph.add_run(f"{label}: ").bold = True
        run = paragraph.add_run(value)
        if label == "Trạng thái" and status == "Dự thảo":
            run.font.color.rgb = RGBColor(0xC0, 0x50, 0x00)


def _ascii_slug(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^A-Za-z0-9.-]+", "-", text).strip("-.")
    return re.sub(r"-{2,}", "-", text)


def file_name(kind: str, scope: str, start: str, end: str, ext: str = "docx") -> str:
    """Tên file ASCII theo quy ước `<Loai>_<pham-vi>_<tu-ngay>_<den-ngay>.<ext>` (ngày yyyy-mm-dd)."""
    for value in (start, end):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError(f"ngày phải dạng yyyy-mm-dd: {value!r}")
    return f"{_ascii_slug(kind)}_{_ascii_slug(scope).lower()}_{start}_{end}.{ext.lstrip('.')}"


def save(doc: Any, name_or_path: str, *, directory: str = "/work") -> str:
    """Lưu vào `/work/<ten-file>.docx` (tên ASCII, không dấu/khoảng trắng); trả về đường dẫn."""
    name = os.path.basename(name_or_path)
    if not _SAFE_NAME.match(name):
        raise ValueError(f"tên file phải ASCII, không khoảng trắng, đuôi .docx: {name!r} (dùng file_name(...))")
    path = os.path.join(directory, name) if os.path.dirname(name_or_path) == "" else name_or_path
    doc.save(path)
    return path


def summarize(path: str) -> dict[str, Any]:
    """Mở lại file để kiểm tra: heading theo thứ tự, số đoạn, số bảng và kích thước, có phần nguồn hay không,
    placeholder sót (`{{...}}`, `TODO`, `xxx`)."""
    doc = Document(path)
    headings = [(p.style.name, p.text) for p in doc.paragraphs
                if p.style is not None and (p.style.name.startswith("Heading") or p.style.name == "Title")]
    text = "\n".join(p.text for p in doc.paragraphs)
    for table in doc.tables:
        for row in table.rows:
            text += "\n" + " | ".join(cell.text for cell in row.cells)
    leftovers = sorted(set(re.findall(r"\{\{[^}]*\}\}|\bTODO\b|\bxxx\b", text)))
    return {
        "file": os.path.basename(path),
        "headings": [f"{style}: {title}" for style, title in headings],
        "paragraphs": len(doc.paragraphs),
        "tables": [{"rows": len(t.rows), "cols": len(t.columns)} for t in doc.tables],
        "has_sources_section": any(title == SOURCES_HEADING for _, title in headings),
        "leftover_placeholders": leftovers,
    }


if __name__ == "__main__":  # python3 docx_helpers.py /work/file.docx → in tóm tắt
    import sys

    print(json.dumps(summarize(sys.argv[1]), ensure_ascii=False, indent=2))
