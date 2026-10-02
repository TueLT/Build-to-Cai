"""Chunk theo heading (ADR 010 §10): locator duy nhất (sửa B6) và tiền tố tiêu đề + đường dẫn heading."""

from knowledge.chunking import (
    CHUNK_MAX_CHARS, Document, chunk_document, clean_heading, document_title, split_sections,
)
from knowledge.ingest import chunk_id_for


def _long_section(label: str, paragraphs: int = 12) -> str:
    # Mỗi đoạn ~700 ký tự → section vượt ngưỡng, bị tách thành nhiều phần.
    return "\n\n".join(f"{label} đoạn {i}: " + "nội dung tổng hợp " * 40 for i in range(paragraphs))


def _document() -> Document:
    text = "\n".join([
        "# Sổ tay tổng hợp",
        "",
        "Lời mở đầu ngắn.",
        "## Quy trình",
        _long_section("A"),
        "### Bước kiểm tra",
        "Kiểm tra lần một.",
        "## Quy trình",  # heading lặp lại
        _long_section("B"),
        "### Bước kiểm tra",  # heading con lặp lại dưới heading lặp
        "Kiểm tra lần hai.",
    ])
    return Document(document_id="so-tay", title="Sổ tay tổng hợp", text=text, version="v1")


def test_locators_and_chunk_ids_are_unique_with_repeated_headings_and_split_sections():
    document = _document()
    chunks = chunk_document(document)
    locators = [chunk.locator for chunk in chunks]
    assert len(locators) == len(set(locators))
    assert len({chunk_id_for(document, locator) for locator in locators}) == len(chunks)

    by_section: dict[str, list] = {}
    for chunk in chunks:
        by_section.setdefault(chunk.section_locator, []).append(chunk)
    # Section dài bị tách ≥3 phần; mỗi phần có số thứ tự riêng.
    assert len(by_section["Quy trình"]) >= 3 and len(by_section["Quy trình #2"]) >= 3
    assert [c.part for c in by_section["Quy trình"]] == list(range(1, len(by_section["Quy trình"]) + 1))
    assert all(len(c.body) <= CHUNK_MAX_CHARS for c in chunks)
    assert {"Quy trình > Bước kiểm tra", "Quy trình #2 > Bước kiểm tra"} <= set(by_section)
    # Không còn locator kiểu "(tiếp)" gây trùng.
    assert not any("(tiếp)" in locator for locator in locators)


def test_chunk_text_is_prefixed_with_title_and_heading_path():
    chunks = chunk_document(_document())
    nested = next(c for c in chunks if c.section_locator == "Quy trình #2 > Bước kiểm tra")
    assert nested.text.startswith("Sổ tay tổng hợp\nQuy trình > Bước kiểm tra\n\n")
    assert "Kiểm tra lần hai." in nested.text
    preamble = next(c for c in chunks if c.section_locator == "Mở đầu")
    assert preamble.text.startswith("Sổ tay tổng hợp\nMở đầu")


def test_title_heading_is_not_part_of_section_paths():
    sections = split_sections("# Tiêu đề\n\n## Một\nA\n## Hai\nB\n")
    assert [(s.path, s.locator, s.body) for s in sections] == [(("Một",), "Một", "A"), (("Hai",), "Hai", "B")]


def test_google_docs_heading_markup_is_stripped_from_locator_and_prefix():
    """AB-41: bản export Google Docs để lại `**…**` và escape trong heading; locator/tiền tố không mang markup."""
    text = ("# **Quy định pháp lý phương tiện**\n\n## **1\\. Mục đích và phạm vi**\nNội dung **giữ nguyên**.\n"
            "## __Mã KHOA_PHAP_LY__\nB\n")
    document = Document(document_id="quy-dinh", title=document_title(text, "fallback"), text=text, version="v1")
    chunks = chunk_document(document)
    assert document.title == "Quy định pháp lý phương tiện"
    assert [chunk.locator for chunk in chunks] == ["1. Mục đích và phạm vi", "Mã KHOA_PHAP_LY"]
    assert chunks[0].text.startswith("Quy định pháp lý phương tiện\n1. Mục đích và phạm vi\n\n")
    assert "Nội dung **giữ nguyên**." in chunks[0].text  # thân section không đổi
    assert clean_heading(r"Bảng 2\-3 \(tổng hợp\)") == "Bảng 2-3 (tổng hợp)"
    assert clean_heading("KHOA_PHAP_LY") == "KHOA_PHAP_LY"
