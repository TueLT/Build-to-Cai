"""Tách tài liệu Markdown theo heading (ADR 010 §8, §10).

- Mỗi section heading là một đơn vị trích dẫn; `full_context` trích theo section, `indexed` chunk
  theo section (không gộp nhiều section vào một chunk để citation trỏ đúng chỗ).
- Section dài hơn ngưỡng được tách theo đoạn, giữ overlap; mỗi phần có số thứ tự.
- Locator duy nhất trong tài liệu (sửa B6): đường dẫn heading + số thứ tự khi heading lặp lại +
  số phần khi section bị tách. Không còn locator trùng kiểu `"{heading} (tiếp)"`.
- Text đem embed có tiền tố tiêu đề tài liệu + đường dẫn heading.
- Tên heading bỏ markup Markdown mà bản export Google Docs để lại (`**đậm**`, `__đậm__`, escape `\\.`) trước khi vào
  locator/tiền tố (AB-41); thân section giữ nguyên.
"""

import hashlib
import re
from dataclasses import dataclass

# Heuristic T06 (đề xuất, ADR 008 §6): ~800 token/chunk, ~100 token overlap, 4 ký tự/token.
CHUNK_MAX_CHARS = 3200
CHUNK_OVERLAP_CHARS = 400

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
PREAMBLE_LOCATOR = "Mở đầu"
PATH_SEPARATOR = " > "
_EMPHASIS_RE = re.compile(r"(\*\*|__)(.+?)\1")
_ESCAPE_RE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|~<>])")


def clean_heading(text: str) -> str:
    """Tên heading không còn markup nhấn mạnh/escape của Markdown: `**1\\. Mục đích**` → `1. Mục đích`."""
    return _ESCAPE_RE.sub(r"\1", _EMPHASIS_RE.sub(r"\2", text)).strip()


@dataclass(frozen=True)
class Document:
    """Một tài liệu của corpus sau khi đọc từ nguồn (file của Template, Drive...)."""

    document_id: str
    title: str
    text: str
    version: str

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Section:
    """Nội dung dưới một heading (không gồm dòng heading), kèm đường dẫn heading từ gốc."""

    path: tuple[str, ...]
    body: str
    locator: str


@dataclass(frozen=True)
class Chunk:
    locator: str
    section_locator: str
    part: int
    parts: int
    body: str
    # Text đem embed/trả làm excerpt: tiêu đề tài liệu + đường dẫn heading + nội dung.
    text: str


def document_title(markdown: str, fallback: str) -> str:
    """Tiêu đề là heading cấp 1 đầu tiên nếu tài liệu mở đầu bằng nó; không thì dùng fallback."""
    for line in markdown.splitlines():
        if not line.strip():
            continue
        match = _HEADING_RE.match(line)
        if match and len(match.group(1)) == 1 and clean_heading(match.group(2)):
            return clean_heading(match.group(2))
        break
    return fallback


def split_sections(markdown: str) -> list[Section]:
    """Section theo heading ATX; heading cấp 1 mở đầu tài liệu là tiêu đề, không vào đường dẫn."""
    lines = markdown.splitlines()
    title_line = None
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        match = _HEADING_RE.match(line)
        if match and len(match.group(1)) == 1:
            title_line = index
        break

    # Heading trùng tên dưới cùng heading cha được đánh số ở chính nút đó ("Quy trình #2"), nên
    # section con kế thừa số của cha ("Quy trình #2 > Bước kiểm tra"): locator duy nhất và đọc được.
    raw: list[tuple[tuple[str, ...], tuple[str, ...], list[str]]] = []
    stack: list[tuple[int, str, str]] = []  # (cấp, tên heading, tên hiển thị đã đánh số)
    occurrences: dict[tuple[tuple[str, ...], str], int] = {}
    current: list[str] = []
    path: tuple[str, ...] = ()
    display: tuple[str, ...] = ()
    for index, line in enumerate(lines):
        if index == title_line:
            continue
        match = _HEADING_RE.match(line)
        if match and clean_heading(match.group(2)):
            raw.append((path, display, current))
            level, name = len(match.group(1)), clean_heading(match.group(2))
            while stack and stack[-1][0] >= level:
                stack.pop()
            parent = tuple(label for _, _, label in stack)
            occurrences[(parent, name)] = occurrences.get((parent, name), 0) + 1
            count = occurrences[(parent, name)]
            stack.append((level, name, name if count == 1 else f"{name} #{count}"))
            path = tuple(heading for _, heading, _ in stack)
            display = tuple(label for _, _, label in stack)
            current = []
        else:
            current.append(line)
    raw.append((path, display, current))

    sections: list[Section] = []
    for section_path, labels, body_lines in raw:
        body = "\n".join(body_lines).strip()
        if not body:
            continue
        locator = PATH_SEPARATOR.join(labels) or PREAMBLE_LOCATOR
        sections.append(Section(path=section_path, body=body, locator=locator))
    return sections


def split_long_body(body: str, max_chars: int = CHUNK_MAX_CHARS, overlap: int = CHUNK_OVERLAP_CHARS) -> list[str]:
    """Tách theo đoạn; đoạn đơn lẻ vượt ngưỡng bị cắt cứng. Mỗi phần mới mang overlap của phần trước."""
    paragraphs: list[str] = []
    for part in (p.strip() for p in body.split("\n\n")):
        while len(part) > max_chars:
            paragraphs.append(part[:max_chars])
            part = part[max_chars - overlap:]
        if part:
            paragraphs.append(part)
    chunks: list[str] = []
    buffer = ""
    for paragraph in paragraphs:
        if buffer and len(buffer) + 2 + len(paragraph) > max_chars:
            chunks.append(buffer)
            tail = buffer[-overlap:] if overlap else ""
            buffer = (tail + "\n\n" + paragraph) if tail and len(tail) + 2 + len(paragraph) <= max_chars else paragraph
        else:
            buffer = (buffer + "\n\n" + paragraph) if buffer else paragraph
    if buffer:
        chunks.append(buffer)
    return chunks


def chunk_prefix(title: str, section: Section) -> str:
    heading = PATH_SEPARATOR.join(section.path) or PREAMBLE_LOCATOR
    return f"{title}\n{heading}"


def chunk_document(document: Document, max_chars: int = CHUNK_MAX_CHARS) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section in split_sections(document.text):
        parts = split_long_body(section.body, max_chars) if len(section.body) > max_chars else [section.body]
        prefix = chunk_prefix(document.title, section)
        for index, body in enumerate(parts, start=1):
            locator = section.locator if len(parts) == 1 else f"{section.locator} (phần {index}/{len(parts)})"
            chunks.append(Chunk(locator=locator, section_locator=section.locator, part=index, parts=len(parts),
                                body=body, text=f"{prefix}\n\n{body}"))
    return chunks


def corpus_content_hash(documents: list[Document]) -> str:
    """Hash nội dung cả corpus: mọi tài liệu theo document_id; đổi một tài liệu là đổi hash."""
    digest = hashlib.sha256()
    for document in sorted(documents, key=lambda item: item.document_id):
        digest.update(f"{document.document_id}\0{document.content_hash}\n".encode("utf-8"))
    return digest.hexdigest()
