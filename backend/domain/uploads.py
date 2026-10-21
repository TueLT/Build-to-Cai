"""Kiểm file tải lên hội thoại (Spec 026 §1): loại theo đuôi **và** nội dung thật, metadata bảng.

Chỉ nhận CSV, XLSX, TXT, MD, JSON, PNG, JPG, PDF, DOCX. Đuôi phải khớp nội dung:

- PNG/JPG: magic bytes (`\\x89PNG\\r\\n\\x1a\\n`, `\\xff\\xd8\\xff`).
- XLSX: zip hợp lệ có `[Content_Types].xml` và `xl/workbook.xml`; tổng dung lượng giải nén và số mục có trần (chống
  zip bomb); XML có DOCTYPE/ENTITY bị từ chối.
- CSV/TXT/MD/JSON: UTF-8 hợp lệ (cho phép BOM), không có byte NUL; JSON phải parse được; CSV phải có ít nhất một dòng.
- PDF/DOCX (Spec 169): kiểm nhanh ở đây (`domain.documents.looks_like`); chữ được rút sau đó trong process con
  (`task_services.document_text`) và lưu thành blob riêng để agent đọc như file văn bản.

Bảng (CSV, XLSX) có `table_meta`: số dòng (không tính dòng tiêu đề), số cột, tên cột, tên sheet và vài dòng đầu
(`MAX_PREVIEW_ROWS`, ô cắt `MAX_CELL_CHARS`) để agent không có sandbox thấy preview mà không phải đọc lại file.
Module thuần: không đọc DB/env, không log nội dung.
"""

import csv
import io
import json
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from typing import Any, Literal
from xml.etree import ElementTree

FileKind = Literal["table", "text", "image"]

# Đuôi → (mime, loại). `jpeg` là tên khác của `jpg`.
ALLOWED_TYPES: dict[str, tuple[str, FileKind]] = {
    "csv": ("text/csv", "table"),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "table"),
    "txt": ("text/plain", "text"),
    "md": ("text/markdown", "text"),
    "json": ("application/json", "text"),
    "png": ("image/png", "image"),
    "jpg": ("image/jpeg", "image"),
    "jpeg": ("image/jpeg", "image"),
    # Spec 169: tài liệu là "text" với agent (đọc phần chữ đã rút); tải về vẫn là file gốc.
    "pdf": ("application/pdf", "text"),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "text"),
}
KIND_OF_MIME: dict[str, FileKind] = {mime: kind for mime, kind in ALLOWED_TYPES.values()}

MAX_NAME_CHARS = 200
# Preview lưu sẵn trong `table_meta` (context lấy `CAI_UPLOAD_TABLE_PREVIEW_ROWS` dòng đầu, không vượt số này).
MAX_PREVIEW_ROWS = 20
MAX_CELL_CHARS = 200
MAX_COLUMNS = 60
# Chống zip bomb: XLSX giải nén không vượt ngần này byte / mục.
MAX_XLSX_UNCOMPRESSED_BYTES = 200_000_000
MAX_XLSX_ENTRIES = 10_000
MAX_XLSX_SHEETS = 50

_PNG = b"\x89PNG\r\n\x1a\n"
_JPEG = b"\xff\xd8\xff"
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_SPACES = re.compile(r"\s+")
_MAIN_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PKG_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_COLUMN_REF = re.compile(r"^([A-Z]+)")


class UploadRejected(Exception):
    """File bị từ chối; `code` là mã lỗi API (`file_type_not_allowed`, `file_content_mismatch`, `file_empty`…)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class InspectedFile:
    name: str
    extension: str
    mime_type: str
    kind: FileKind
    table_meta: dict[str, Any] | None = field(default=None)

    @property
    def document(self) -> bool:
        """PDF/DOCX: cần rút chữ (Spec 169) trước khi lưu."""
        return self.extension in ("pdf", "docx")


def sanitize_name(raw: str | None) -> str:
    """Tên hiển thị an toàn: bỏ đường dẫn (cả `/` và `\\`), ký tự điều khiển, gom khoảng trắng, NFC, tối đa
    `MAX_NAME_CHARS` ký tự (giữ đuôi). Tên rỗng → `file`."""
    name = unicodedata.normalize("NFC", raw or "")
    name = re.split(r"[\\/]", name)[-1]
    name = _SPACES.sub(" ", _CONTROL.sub("", name)).strip().strip(".").strip()
    if not name:
        return "file"
    if len(name) > MAX_NAME_CHARS:
        stem, dot, extension = name.rpartition(".")
        if dot and 0 < len(extension) <= 10:
            name = stem[: MAX_NAME_CHARS - len(extension) - 1] + "." + extension
        else:
            name = name[:MAX_NAME_CHARS]
    return name


def extension_of(name: str) -> str:
    _, dot, extension = name.rpartition(".")
    return extension.lower() if dot else ""


def inspect_upload(raw_name: str | None, content: bytes) -> InspectedFile:
    """Kiểm tên + nội dung; trả loại và metadata bảng, hoặc raise `UploadRejected`."""
    name = sanitize_name(raw_name)
    extension = extension_of(name)
    if extension not in ALLOWED_TYPES:
        allowed = ", ".join(sorted({key.upper() for key in ALLOWED_TYPES if key != "jpeg"}))
        raise UploadRejected("file_type_not_allowed", f"Chỉ nhận file {allowed}.")
    if not content:
        raise UploadRejected("file_empty", "File rỗng.")
    mime, kind = ALLOWED_TYPES[extension]
    meta: dict[str, Any] | None = None
    if mime == "image/png":
        _require(content.startswith(_PNG), extension)
    elif mime == "image/jpeg":
        _require(content.startswith(_JPEG), extension)
    elif extension == "xlsx":
        meta = xlsx_meta(content)
    elif extension in ("pdf", "docx"):
        from domain.documents import looks_like

        looks_like(extension, content)
    else:
        text = decode_text(content, extension)
        if extension == "json":
            try:
                json.loads(text)
            except ValueError:
                raise UploadRejected("file_content_mismatch", "File .json không phải JSON hợp lệ.") from None
        elif extension == "csv":
            meta = csv_meta(text)
    return InspectedFile(name=name, extension=extension, mime_type=mime, kind=kind, table_meta=meta)


def _require(ok: bool, extension: str) -> None:
    if not ok:
        raise UploadRejected("file_content_mismatch", f"Nội dung file không đúng định dạng .{extension}.")


def decode_text(content: bytes, extension: str = "txt") -> str:
    """UTF-8 hợp lệ (bỏ BOM), không có byte NUL; ngược lại nội dung không phải văn bản như đuôi khai."""
    if b"\x00" in content:
        raise UploadRejected("file_content_mismatch", f"File .{extension} phải là văn bản UTF-8.")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise UploadRejected("file_content_mismatch", f"File .{extension} phải là văn bản UTF-8.") from None


def _cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return text if len(text) <= MAX_CELL_CHARS else text[: MAX_CELL_CHARS - 1] + "…"


def _table_meta(header: list[str], row_count: int, column_count: int, preview: list[list[str]],
                sheets: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "row_count": row_count,
        "column_count": column_count,
        "columns": [_cell(item) for item in header[:MAX_COLUMNS]],
        "preview": [[_cell(item) for item in row[:MAX_COLUMNS]] for row in preview[:MAX_PREVIEW_ROWS]],
    }
    if sheets is not None:
        meta["sheets"] = sheets
    return meta


def csv_meta(text: str) -> dict[str, Any]:
    """Dòng đầu là tiêu đề; số dòng không tính tiêu đề và dòng trống."""
    try:
        reader = csv.reader(io.StringIO(text))
        header: list[str] | None = None
        rows = 0
        columns = 0
        preview: list[list[str]] = []
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            columns = max(columns, len(row))
            if header is None:
                header = [cell.strip() for cell in row]
                continue
            rows += 1
            if len(preview) < MAX_PREVIEW_ROWS:
                preview.append(row)
    except csv.Error:
        raise UploadRejected("file_content_mismatch", "File .csv không đọc được như CSV.") from None
    if header is None:
        raise UploadRejected("file_content_mismatch", "File .csv không có dòng dữ liệu nào.")
    return _table_meta(header, rows, columns, preview)


# --- XLSX (không thêm dependency: đọc thẳng Office Open XML trong zip) ---


def _column_index(reference: str | None, fallback: int) -> int:
    match = _COLUMN_REF.match(reference or "")
    if not match:
        return fallback
    index = 0
    for char in match.group(1):
        index = index * 26 + (ord(char) - 64)
    return index - 1


def _safe_xml(archive: zipfile.ZipFile, member: str) -> bytes:
    data = archive.read(member)
    head = data[:4096].upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
        raise UploadRejected("file_content_mismatch", "File .xlsx chứa XML không được phép (DOCTYPE/ENTITY).")
    return data


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = ElementTree.fromstring(_safe_xml(archive, "xl/sharedStrings.xml"))
    return ["".join(node.text or "" for node in item.iter(f"{_MAIN_NS}t")) for item in root.iter(f"{_MAIN_NS}si")]


def _sheet_targets(archive: zipfile.ZipFile) -> list[tuple[str, str]]:
    workbook = ElementTree.fromstring(_safe_xml(archive, "xl/workbook.xml"))
    relations: dict[str, str] = {}
    if "xl/_rels/workbook.xml.rels" in archive.namelist():
        rels = ElementTree.fromstring(_safe_xml(archive, "xl/_rels/workbook.xml.rels"))
        for rel in rels.iter(f"{_PKG_REL_NS}Relationship"):
            target = rel.get("Target", "")
            target = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
            relations[rel.get("Id", "")] = target
    sheets = []
    for sheet in workbook.iter(f"{_MAIN_NS}sheet"):
        target = relations.get(sheet.get(f"{_REL_NS}id", ""))
        if target:
            sheets.append((sheet.get("name", ""), target))
    return sheets[:MAX_XLSX_SHEETS]


def _cell_value(cell: ElementTree.Element, shared: list[str]) -> str:
    kind = cell.get("t")
    if kind == "inlineStr":
        return "".join(node.text or "" for node in cell.iter(f"{_MAIN_NS}t"))
    value = cell.find(f"{_MAIN_NS}v")
    text = value.text if value is not None and value.text is not None else ""
    if kind == "s":
        try:
            return shared[int(text)]
        except (ValueError, IndexError):
            return ""
    if kind == "b":
        return "TRUE" if text == "1" else "FALSE"
    return text


def _sheet_rows(archive: zipfile.ZipFile, member: str, shared: list[str], keep: int) -> tuple[int, int, list[list[str]]]:
    """(số dòng khác rỗng, số cột lớn nhất, `keep` dòng đầu) của một sheet."""
    rows = columns = 0
    kept: list[list[str]] = []
    data = _safe_xml(archive, member)
    for _, element in ElementTree.iterparse(io.BytesIO(data), events=("end",)):
        if element.tag != f"{_MAIN_NS}row":
            continue
        values: dict[int, str] = {}
        for position, cell in enumerate(element.iter(f"{_MAIN_NS}c")):
            value = _cell_value(cell, shared)
            if value != "":
                values[_column_index(cell.get("r"), position)] = value
        element.clear()
        if not values:
            continue
        width = max(values) + 1
        columns = max(columns, width)
        rows += 1
        if len(kept) < keep:
            kept.append([values.get(index, "") for index in range(width)])
    return rows, columns, kept


def xlsx_meta(content: bytes) -> dict[str, Any]:
    """Sheet đầu tiên: dòng đầu là tiêu đề; `sheets` liệt kê mọi sheet (tên, số dòng, số cột)."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile:
        raise UploadRejected("file_content_mismatch", "Nội dung file không đúng định dạng .xlsx.") from None
    with archive:
        infos = archive.infolist()
        names = {info.filename for info in infos}
        if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
            raise UploadRejected("file_content_mismatch", "Nội dung file không đúng định dạng .xlsx.")
        if len(infos) > MAX_XLSX_ENTRIES or sum(info.file_size for info in infos) > MAX_XLSX_UNCOMPRESSED_BYTES:
            raise UploadRejected("file_content_mismatch", "File .xlsx giải nén quá lớn.")
        try:
            shared = _shared_strings(archive)
            targets = _sheet_targets(archive)
            sheets: list[dict[str, Any]] = []
            first: tuple[int, int, list[list[str]]] | None = None
            for index, (name, target) in enumerate(targets):
                if target not in names:
                    continue
                rows, columns, kept = _sheet_rows(archive, target, shared, MAX_PREVIEW_ROWS + 1 if index == 0 else 1)
                sheets.append({"name": _cell(name), "row_count": max(rows - 1, 0), "column_count": columns})
                if first is None:
                    first = (rows, columns, kept)
        except UploadRejected:
            raise
        except (ElementTree.ParseError, KeyError, ValueError, zipfile.BadZipFile, RuntimeError):
            raise UploadRejected("file_content_mismatch", "File .xlsx bị hỏng hoặc không đọc được.") from None
    if first is None:
        return _table_meta([], 0, 0, [], sheets)
    rows, columns, kept = first
    header = kept[0] if kept else []
    return _table_meta(header, max(rows - 1, 0), columns, kept[1:], sheets)


def describe_for_model(name: str, mime_type: str, size_bytes: int, table_meta: dict[str, Any] | None,
                       text_meta: dict[str, Any] | None = None) -> str:
    """Một dòng mô tả file (tên, loại, kích thước, số dòng/cột + tên cột, sheet; tài liệu: số trang, số ký tự chữ) cho
    model và evidence."""
    parts = [f"{name} ({mime_type}, {size_bytes} byte"]
    if text_meta:
        if text_meta.get("pages"):
            parts.append(f", {text_meta['pages']} trang")
        chars = int(text_meta.get("chars") or 0)
        parts.append(f", {chars} ký tự chữ" if chars else ", không có lớp chữ (bản scan)")
        if text_meta.get("truncated"):
            parts.append(", chữ đã cắt bớt")
    if table_meta:
        parts.append(f", {table_meta.get('row_count', 0)} dòng, {table_meta.get('column_count', 0)} cột")
        if table_meta.get("columns"):
            parts.append(f"; cột: {', '.join(table_meta['columns'])}")
        if table_meta.get("sheets"):
            parts.append(f"; sheet: {', '.join(item['name'] for item in table_meta['sheets'])}")
    parts.append(")")
    return "".join(parts)
