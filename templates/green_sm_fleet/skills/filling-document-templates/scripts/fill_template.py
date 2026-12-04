"""Điền bản sao của file mẫu .docx/.xlsx cho skill `filling-document-templates` (chạy trong sandbox_run).

Không bao giờ ghi đè file mẫu: luôn đọc `src` và ghi ra `dst` khác.

Dùng:
    import sys; sys.path.insert(0, "/work/skills/filling-document-templates/scripts")
    from datetime import date
    from fill_template import list_placeholders, fill_docx, fill_xlsx
    print(list_placeholders("/work/Mau_bao-cao.docx"))
    report = fill_docx("/work/Mau_bao-cao.docx", "/work/Bao-cao_khu-vuc-1.docx",
                       {"ky_bao_cao": "<kỳ báo cáo>", "tong": "1.234,5", "ngay": date(2026, 1, 31)})
    print(report)   # {"replaced": {...}, "missing": [...], "leftover": [...]}

Ngày/giờ Python trong `values` thành chữ theo `locale` ("vi" mặc định: dd/mm/yyyy; "en": mm/dd/yyyy; hoặc dict ghi đè
từng khóa `date`, `datetime`, `xl_date`, `xl_datetime`). Số và chuỗi giữ nguyên như truyền vào.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date, datetime
from typing import Any, Iterator

__all__ = ["list_placeholders", "fill_docx", "fill_xlsx", "get_locale", "LOCALES", "PLACEHOLDER"]

PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}")
LOCALES: dict[str, dict[str, str]] = {
    "vi": {"date": "%d/%m/%Y", "datetime": "%H:%M %d/%m/%Y", "xl_date": "dd/mm/yyyy", "xl_datetime": "dd/mm/yyyy hh:mm"},
    "en": {"date": "%m/%d/%Y", "datetime": "%m/%d/%Y %H:%M", "xl_date": "mm/dd/yyyy", "xl_datetime": "mm/dd/yyyy hh:mm"},
}


def _check_paths(src: str, dst: str, ext: str) -> None:
    if not src.lower().endswith(ext) or not dst.lower().endswith(ext):
        raise ValueError(f"src và dst phải là file {ext}")
    if not os.path.exists(src):
        raise FileNotFoundError(src)
    if os.path.realpath(src) == os.path.realpath(dst):
        raise ValueError("dst trùng file mẫu: không ghi đè mẫu, đặt tên file mới cho bản đã điền")


def get_locale(locale: str | dict[str, str] = "vi") -> dict[str, str]:
    """Tên locale trong `LOCALES`, hoặc dict ghi đè từng khóa trên nền "vi"; trả về dict đủ khóa."""
    if isinstance(locale, str):
        if locale not in LOCALES:
            raise ValueError(f"locale không có: {locale!r} (có {sorted(LOCALES)}; hoặc truyền dict)")
        return LOCALES[locale]
    return {**LOCALES["vi"], **locale}


def _text(value: Any, locale: str | dict[str, str] = "vi") -> str:
    loc = get_locale(locale)
    if isinstance(value, datetime):
        return value.strftime(loc["datetime"])
    if isinstance(value, date):
        return value.strftime(loc["date"])
    return "" if value is None else str(value)


# ---- DOCX ---------------------------------------------------------------------------------------------------------

def _docx_containers(doc: Any) -> Iterator[Any]:
    """Thân bài + header/footer đã định nghĩa của mọi section (không tạo header mới cho section đang link)."""
    yield doc
    for section in doc.sections:
        for part in (section.header, section.footer, section.first_page_header, section.first_page_footer,
                     section.even_page_header, section.even_page_footer):
            if not part.is_linked_to_previous:
                yield part


def _docx_paragraphs(container: Any) -> Iterator[Any]:
    yield from container.paragraphs
    for table in container.tables:
        for row in table.rows:
            seen = set()
            for cell in row.cells:
                if id(cell._tc) in seen:  # ô gộp xuất hiện nhiều lần trong row.cells
                    continue
                seen.add(id(cell._tc))
                yield from _docx_paragraphs(cell)


def _replace_in_paragraph(paragraph: Any, values: dict[str, Any], counts: dict[str, int],
                          locale: str | dict[str, str] = "vi") -> None:
    runs = list(paragraph.runs)
    if not runs:
        return
    full = "".join(run.text for run in runs)
    matches = [m for m in PLACEHOLDER.finditer(full) if m.group(1) in values]
    if not matches:
        return
    # Ranh giới ký tự của từng run trong chuỗi ghép.
    bounds = []
    position = 0
    for run in runs:
        bounds.append((position, position + len(run.text)))
        position += len(run.text)
    # Thay từ cuối lên để chỉ số phía trước không đổi. Chữ thay thế nằm ở run chứa ký tự đầu của placeholder (giữ
    # style của run đó); phần placeholder ở các run sau bị cắt khỏi run tương ứng.
    # Placeholder sau trong cùng run đã thay trước, nhưng nằm sau `end` nên vị trí cũ của placeholder này vẫn đúng.
    texts = [run.text for run in runs]
    for match in reversed(matches):
        start, end = match.span()
        replacement = _text(values[match.group(1)], locale)
        placed = False
        for index, (run_start, run_end) in enumerate(bounds):
            lo, hi = max(start, run_start) - run_start, min(end, run_end) - run_start
            if hi <= lo:  # run không chứa ký tự nào của placeholder
                continue
            texts[index] = texts[index][:lo] + ("" if placed else replacement) + texts[index][hi:]
            placed = True
        counts[match.group(1)] = counts.get(match.group(1), 0) + 1
    for run, text in zip(runs, texts):
        if run.text != text:
            run.text = text


def fill_docx(src: str, dst: str, values: dict[str, Any], *, locale: str | dict[str, str] = "vi") -> dict[str, Any]:
    """Thay `{{key}}` trong đoạn văn, bảng (kể cả bảng lồng), header/footer; giữ style của run chứa placeholder.
    Ngày/giờ trong `values` thành chữ theo `locale`.
    Trả về số lần thay mỗi key, key không thấy trong mẫu (`missing`) và placeholder còn sót (`leftover`)."""
    from docx import Document

    get_locale(locale)
    _check_paths(src, dst, ".docx")
    doc = Document(src)
    counts: dict[str, int] = {}
    for container in _docx_containers(doc):
        for paragraph in _docx_paragraphs(container):
            _replace_in_paragraph(paragraph, values, counts, locale)
    doc.save(dst)
    return {
        "output": dst,
        "replaced": counts,
        "missing": sorted(k for k in values if k not in counts),
        "leftover": sorted(_docx_placeholders(dst)),
    }


def _docx_placeholders(path: str) -> set[str]:
    from docx import Document

    doc = Document(path)
    found: set[str] = set()
    for container in _docx_containers(doc):
        for paragraph in _docx_paragraphs(container):
            found.update(PLACEHOLDER.findall(paragraph.text))
    return found


# ---- XLSX ---------------------------------------------------------------------------------------------------------

def _defined_name_cells(wb: Any) -> dict[str, list[tuple[str, str]]]:
    """Tên vùng (workbook và sheet) → danh sách (sheet, ô)."""
    names: dict[str, list[tuple[str, str]]] = {}
    scopes = [wb.defined_names] + [ws.defined_names for ws in wb.worksheets]
    for scope in scopes:
        for name, definition in scope.items():
            try:
                destinations = list(definition.destinations)
            except Exception:  # noqa: BLE001 — tên trỏ công thức/hằng, không phải ô
                continue
            for sheet, ref in destinations:
                names.setdefault(name, []).append((sheet, ref.replace("$", "")))
    return names


def fill_xlsx(src: str, dst: str, values: dict[str, Any], *, cells: dict[str, Any] | None = None,
              locale: str | dict[str, str] = "vi") -> dict[str, Any]:
    """Điền bản sao file Excel, giữ style ô:
    - key trùng tên vùng (named range) → ghi giá trị vào ô đầu của vùng đó;
    - ô chỉ chứa `{{key}}` → ghi giá trị giữ kiểu (số là số, ngày là ngày);
    - ô có `{{key}}` lẫn chữ → thay trong chuỗi;
    - `cells={"Tên sheet!B3": giá trị}` → ghi thẳng vào ô chỉ định.
    Ngày ở ô General nhận định dạng ô và chữ theo `locale` (mặc định "vi": dd/mm/yyyy).
    openpyxl ghi lại biểu đồ/ảnh của mẫu (có thể mất định dạng) và bỏ shape/text box/macro: sheet có biểu đồ/ảnh
    nằm trong `sheets_with_drawings` của kết quả — báo requester kiểm tra các sheet đó."""
    from openpyxl import load_workbook

    loc = get_locale(locale)
    _check_paths(src, dst, ".xlsx")
    wb = load_workbook(src)
    counts: dict[str, int] = {}
    drawings = [ws.title for ws in wb.worksheets if getattr(ws, "_charts", None) or getattr(ws, "_images", None)]

    def write(cell: Any, value: Any) -> None:
        cell.value = value
        if isinstance(value, (date, datetime)) and cell.number_format in ("General", "yyyy-mm-dd h:mm:ss",
                                                                          "yyyy-mm-dd"):
            cell.number_format = loc["xl_datetime"] if isinstance(value, datetime) else loc["xl_date"]

    named = _defined_name_cells(wb)
    for key, value in values.items():
        for sheet, ref in named.get(key, []):
            if sheet in wb.sheetnames:
                target = wb[sheet][ref.split(":")[0]]
                write(target, value)
                counts[key] = counts.get(key, 0) + 1

    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if not isinstance(cell.value, str) or "{{" not in cell.value:
                    continue
                whole = PLACEHOLDER.fullmatch(cell.value.strip())
                if whole and whole.group(1) in values:
                    write(cell, values[whole.group(1)])
                    counts[whole.group(1)] = counts.get(whole.group(1), 0) + 1
                    continue

                def substitute(match: re.Match[str]) -> str:
                    key = match.group(1)
                    if key not in values:
                        return match.group(0)
                    counts[key] = counts.get(key, 0) + 1
                    return _text(values[key], loc)

                cell.value = PLACEHOLDER.sub(substitute, cell.value)

    for address, value in (cells or {}).items():
        sheet, _, ref = address.rpartition("!")
        sheet = sheet.strip("'") or wb.active.title
        write(wb[sheet][ref], value)
        counts[address] = counts.get(address, 0) + 1

    wb.save(dst)
    return {
        "output": dst,
        "replaced": counts,
        "missing": sorted(k for k in values if k not in counts),
        "leftover": sorted(_xlsx_placeholders(dst)),
        "sheets_with_drawings": drawings,
    }


def _xlsx_placeholders(path: str) -> set[str]:
    from openpyxl import load_workbook

    wb = load_workbook(path)
    found: set[str] = set()
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            for value in row:
                if isinstance(value, str):
                    found.update(PLACEHOLDER.findall(value))
    return found


# ---- chung --------------------------------------------------------------------------------------------------------

def list_placeholders(path: str) -> dict[str, Any]:
    """Xem mẫu trước khi điền: placeholder `{{key}}` (và tên vùng, sheet, header dòng 1 với .xlsx; heading với .docx)."""
    lower = path.lower()
    if lower.endswith(".docx"):
        from docx import Document

        doc = Document(path)
        headings = [p.text for p in doc.paragraphs if p.style is not None and p.style.name.startswith("Heading")]
        return {"placeholders": sorted(_docx_placeholders(path)), "headings": headings,
                "tables": [{"rows": len(t.rows), "cols": len(t.columns)} for t in doc.tables]}
    if lower.endswith(".xlsx"):
        from openpyxl import load_workbook

        wb = load_workbook(path)
        return {"placeholders": sorted(_xlsx_placeholders(path)),
                "defined_names": {k: [f"{s}!{r}" for s, r in v] for k, v in _defined_name_cells(wb).items()},
                "sheets": {ws.title: {"rows": ws.max_row, "cols": ws.max_column,
                                      "row1": [c.value for c in ws[1]]} for ws in wb.worksheets}}
    raise ValueError("chỉ hỗ trợ .docx và .xlsx (file .doc/.xls cũ: báo requester lưu lại dạng mới)")


if __name__ == "__main__":  # python3 fill_template.py /work/mau.docx → in placeholder của mẫu
    import sys

    print(json.dumps(list_placeholders(sys.argv[1]), ensure_ascii=False, indent=2, default=str))
