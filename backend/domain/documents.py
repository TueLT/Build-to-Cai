"""Chữ của tài liệu PDF và DOCX tải lên hội thoại (Spec 169): kiểm nội dung thật và rút văn bản để agent đọc.

- `looks_like(extension, content)`: kiểm nhanh trong process API (magic `%PDF-`; DOCX là zip có `[Content_Types].xml` và
  `word/document.xml`, có trần giải nén chống zip bomb). Không parse cả file.
- `extract_text(extension, content)`: rút chữ. **Chỉ gọi trong process con** (`task_services.document_text`, có trần bộ
  nhớ, CPU và thời gian) vì parser PDF chạy trên dữ liệu người dùng.
  - PDF (pypdf): chữ từng trang, mỗi trang mở đầu bằng dòng `--- Trang N ---` để agent dẫn số trang; tối đa `MAX_PAGES`
    trang. PDF có mật khẩu mở → `file_encrypted`; PDF chỉ đặt quyền (mật khẩu chủ rỗng cho người đọc) thì đọc được.
    PDF scan không có lớp chữ → văn bản rỗng (không lỗi; giao diện và agent được báo).
  - DOCX (đọc thẳng Office Open XML, không thêm dependency): đoạn văn theo thứ tự; tiêu đề (style "heading N"/"title",
    tra `word/styles.xml`) thành `#`, mục danh sách thành `- `, bảng thành dòng `| ô | ô |`. Bỏ header/footer, chú thích,
    ghi chú lề, phần đã xóa của theo dõi thay đổi. XML có DOCTYPE/ENTITY bị từ chối.
- Văn bản chuẩn NFC, bỏ ký tự điều khiển (trừ xuống dòng/tab), gộp dòng trống; quá `MAX_TEXT_CHARS` ký tự thì cắt và
  `truncated`.

Module thuần: không đọc DB/env, không log nội dung.
"""

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from xml.etree import ElementTree

from domain.uploads import UploadRejected

DOCUMENT_EXTENSIONS = ("pdf", "docx")
DOCUMENT_MIME_TYPES = ("application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
MAX_PAGES = 1_000
MAX_TEXT_CHARS = 1_000_000
# Chống zip bomb cho DOCX (như XLSX).
MAX_DOCX_UNCOMPRESSED_BYTES = 200_000_000
MAX_DOCX_ENTRIES = 10_000

_PDF = b"%PDF-"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_EXTENDED = "{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}"
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_BLANK_RUNS = re.compile(r"\n{3,}")
_TRAILING = re.compile(r"[ \t]+\n")
_HEADING = re.compile(r"^heading ([1-9])$")


@dataclass(frozen=True)
class DocumentText:
    text: str
    pages: int | None
    truncated: bool

    @property
    def chars(self) -> int:
        return len(self.text)

    def meta(self, extension: str) -> dict:
        """`conversation_files.text_meta`: định dạng, số trang (PDF; DOCX khi file ghi), số ký tự, có bị cắt."""
        return {"format": extension, "pages": self.pages, "chars": self.chars, "truncated": self.truncated}


def _mismatch(extension: str) -> UploadRejected:
    return UploadRejected("file_content_mismatch", f"Nội dung file không đúng định dạng .{extension}.")


def _docx_archive(content: bytes) -> zipfile.ZipFile:
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile:
        raise _mismatch("docx") from None
    infos = archive.infolist()
    names = {info.filename for info in infos}
    if "[Content_Types].xml" not in names or "word/document.xml" not in names:
        archive.close()
        raise _mismatch("docx")
    if len(infos) > MAX_DOCX_ENTRIES or sum(info.file_size for info in infos) > MAX_DOCX_UNCOMPRESSED_BYTES:
        archive.close()
        raise UploadRejected("file_content_mismatch", "File .docx giải nén quá lớn.")
    return archive


def looks_like(extension: str, content: bytes) -> None:
    """Kiểm nhanh đuôi khớp nội dung (không parse cả file); sai → `UploadRejected`."""
    if extension == "pdf":
        # Đặc tả cho phép rác trước header (1024 byte đầu); `%PDF-` phải có ở đó.
        if _PDF not in content[:1024]:
            raise _mismatch("pdf")
    elif extension == "docx":
        _docx_archive(content).close()
    else:
        raise ValueError(f"không phải tài liệu: {extension}")


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
    text = _TRAILING.sub("\n", _CONTROL.sub("", text))
    return _BLANK_RUNS.sub("\n\n", text).strip()


def _limited(parts: list[str], pages: int | None, truncated: bool = False) -> DocumentText:
    text = clean_text("\n\n".join(part for part in parts if part))
    if len(text) > MAX_TEXT_CHARS:
        text, truncated = text[:MAX_TEXT_CHARS], True
    return DocumentText(text=text, pages=pages, truncated=truncated)


def extract_text(extension: str, content: bytes) -> DocumentText:
    if extension == "pdf":
        return pdf_text(content)
    if extension == "docx":
        return docx_text(content)
    raise ValueError(f"không phải tài liệu: {extension}")


# --- PDF ---


def pdf_text(content: bytes) -> DocumentText:
    from pypdf import PdfReader
    from pypdf.errors import (
        DependencyError,
        FileNotDecryptedError,
        PdfReadError,
        PdfStreamError,
    )

    looks_like("pdf", content)
    try:
        reader = PdfReader(io.BytesIO(content), strict=False)
        if reader.is_encrypted:
            try:
                opened = reader.decrypt("")
            except (DependencyError, NotImplementedError):
                opened = 0
            if not opened:
                raise UploadRejected("file_encrypted", "PDF có mật khẩu mở: bỏ mật khẩu rồi tải lên lại.")
        total = len(reader.pages)
        parts: list[str] = []
        size = 0
        for number in range(min(total, MAX_PAGES)):
            try:
                page = reader.pages[number].extract_text() or ""
            except (PdfReadError, PdfStreamError, KeyError, ValueError, TypeError, AttributeError):
                page = ""  # một trang hỏng không làm hỏng cả tài liệu
            page = page.strip()
            parts.append(f"--- Trang {number + 1} ---\n{page}" if page else "")
            size += len(page)
            if size > MAX_TEXT_CHARS:
                return _limited(parts, total, truncated=True)
        if not any(parts):
            return DocumentText(text="", pages=total, truncated=False)
        return _limited(parts, total, truncated=total > MAX_PAGES)
    except UploadRejected:
        raise
    except FileNotDecryptedError:
        raise UploadRejected("file_encrypted", "PDF có mật khẩu mở: bỏ mật khẩu rồi tải lên lại.") from None
    except (PdfReadError, PdfStreamError, KeyError, ValueError, TypeError, AttributeError, IndexError,
            RecursionError, OSError):
        raise UploadRejected("file_content_mismatch", "File .pdf bị hỏng hoặc không đọc được.") from None


# --- DOCX ---


def _safe_xml(archive: zipfile.ZipFile, member: str) -> ElementTree.Element:
    data = archive.read(member)
    head = data[:4096].upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
        raise UploadRejected("file_content_mismatch", "File .docx chứa XML không được phép (DOCTYPE/ENTITY).")
    return ElementTree.fromstring(data)


def _heading_styles(archive: zipfile.ZipFile) -> dict[str, int]:
    """styleId → mức tiêu đề, theo tên style gốc (Word luôn ghi tên tiếng Anh "heading 1", kể cả bản địa hóa)."""
    if "word/styles.xml" not in archive.namelist():
        return {}
    levels: dict[str, int] = {}
    for style in _safe_xml(archive, "word/styles.xml").iter(f"{_W}style"):
        name = style.find(f"{_W}name")
        label = (name.get(f"{_W}val") if name is not None else "") or ""
        label = label.strip().lower()
        match = _HEADING.match(label)
        level = 1 if label == "title" else int(match.group(1)) if match else 0
        if level:
            levels[style.get(f"{_W}styleId", "")] = level
    return levels


def _runs_text(node: ElementTree.Element) -> str:
    parts: list[str] = []
    for item in node.iter():
        tag = item.tag
        if tag == f"{_W}t":
            parts.append(item.text or "")
        elif tag == f"{_W}tab":
            parts.append("\t")
        elif tag in (f"{_W}br", f"{_W}cr"):
            parts.append("\n")
        elif tag == f"{_W}noBreakHyphen":
            parts.append("-")
    return "".join(parts)


def _paragraph(node: ElementTree.Element, headings: dict[str, int]) -> str:
    text = _runs_text(node).strip()
    if not text:
        return ""
    props = node.find(f"{_W}pPr")
    if props is not None:
        style = props.find(f"{_W}pStyle")
        level = headings.get(style.get(f"{_W}val", "") if style is not None else "", 0)
        if level:
            return f"{'#' * level} {text}"
        if props.find(f"{_W}numPr") is not None:
            return f"- {text}"
    return text


def _table(node: ElementTree.Element) -> str:
    lines = []
    for row in node.findall(f"{_W}tr"):
        cells = [" ".join(_runs_text(paragraph).strip() for paragraph in cell.iter(f"{_W}p")).strip()
                 for cell in row.findall(f"{_W}tc")]
        if any(cells):
            lines.append("| " + " | ".join(cell.replace("\n", " ").replace("|", "/") for cell in cells) + " |")
    return "\n".join(lines)


def _blocks(node: ElementTree.Element, headings: dict[str, int], out: list[str]) -> None:
    for child in node:
        if child.tag == f"{_W}p":
            out.append(_paragraph(child, headings))
        elif child.tag == f"{_W}tbl":
            out.append(_table(child))
        elif child.tag == f"{_W}sdt":
            content = child.find(f"{_W}sdtContent")
            if content is not None:
                _blocks(content, headings, out)
        elif child.tag in (f"{_W}customXml", f"{_W}ins", f"{_W}smartTag"):
            _blocks(child, headings, out)


def _join_lists(parts: list[str]) -> list[str]:
    """Mục danh sách liền nhau thành một khối (một dòng mỗi mục), không cách nhau dòng trống."""
    out: list[str] = []
    for part in (item for item in parts if item):
        if part.startswith("- ") and out and out[-1].rsplit("\n", 1)[-1].startswith("- "):
            out[-1] = f"{out[-1]}\n{part}"
        else:
            out.append(part)
    return out


def _docx_pages(archive: zipfile.ZipFile) -> int | None:
    if "docProps/app.xml" not in archive.namelist():
        return None
    node = _safe_xml(archive, "docProps/app.xml").find(f"{_EXTENDED}Pages")
    try:
        pages = int((node.text or "").strip()) if node is not None else 0
    except ValueError:
        return None
    return pages if pages > 0 else None


def docx_text(content: bytes) -> DocumentText:
    archive = _docx_archive(content)
    try:
        with archive:
            headings = _heading_styles(archive)
            body = _safe_xml(archive, "word/document.xml").find(f"{_W}body")
            parts: list[str] = []
            if body is not None:
                _blocks(body, headings, parts)
            return _limited(_join_lists(parts), _docx_pages(archive))
    except UploadRejected:
        raise
    except (ElementTree.ParseError, KeyError, ValueError, zipfile.BadZipFile, RuntimeError, RecursionError):
        raise UploadRejected("file_content_mismatch", "File .docx bị hỏng hoặc không đọc được.") from None
