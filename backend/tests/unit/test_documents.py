"""Chữ của PDF/DOCX tải lên (Spec 169): kiểm nội dung, rút chữ (trang, tiêu đề, danh sách, bảng), mật khẩu, bản scan,
trần ký tự, process con có trần, mô tả cho model và phần đọc của `files_read`. Dữ liệu tổng hợp; PDF mẫu in từ Chromium
(`tests/fixtures/documents/brief-tet.pdf`), PDF khác dựng bằng pypdf, DOCX dựng bằng zipfile."""

import io
import subprocess
import threading
import zipfile
from pathlib import Path

import pytest
from pypdf import PdfWriter

from api.errors import ApiError
from domain import documents
from domain.documents import docx_text, extract_text, looks_like, pdf_text
from domain.uploads import UploadRejected, describe_for_model, inspect_upload
from harness.runtime.attachments import FileReader, has_text
from harness.runtime.types import FileQuery
from task_services import document_text

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "documents" / "brief-tet.pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def blank_pdf(*, pages: int = 1, user_password: str | None = None, owner_password: str | None = None) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    if user_password is not None or owner_password is not None:
        writer.encrypt(user_password=user_password or "", owner_password=owner_password, algorithm="RC4-128")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def docx(body: str, *, styles: str | None = None, pages: int | None = None, document_head: str = "") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", f'{document_head}<w:document xmlns:w="{W}"><w:body>{body}</w:body>'
                                              "</w:document>")
        if styles is not None:
            archive.writestr("word/styles.xml", f'<w:styles xmlns:w="{W}">{styles}</w:styles>')
        if pages is not None:
            archive.writestr("docProps/app.xml", '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/'
                                                 f'2006/extended-properties"><Pages>{pages}</Pages></Properties>')
    return buffer.getvalue()


def p(text: str, *, style: str | None = None, numbered: bool = False) -> str:
    props = ""
    if style or numbered:
        props = ("<w:pPr>" + (f'<w:pStyle w:val="{style}"/>' if style else "")
                 + ('<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>' if numbered else "") + "</w:pPr>")
    return f"<w:p>{props}<w:r><w:t>{text}</w:t></w:r></w:p>"


# Style ID bản địa ("u1") nhưng tên gốc tiếng Anh: tiêu đề nhận theo tên.
STYLES = ('<w:style w:type="paragraph" w:styleId="u1"><w:name w:val="heading 1"/></w:style>'
          '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/></w:style>'
          '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/></w:style>')


# --- Kiểm nội dung lúc tải lên ---


def test_upload_accepts_pdf_and_docx_as_text_documents():
    pdf = inspect_upload("Brief Tết.PDF", FIXTURE.read_bytes())
    assert (pdf.kind, pdf.mime_type, pdf.document) == ("text", "application/pdf", True)
    word = inspect_upload("huong-dan.docx", docx(p("Xin chào")))
    assert (word.kind, word.mime_type, word.document) == ("text", DOCX_MIME, True)
    assert not inspect_upload("a.txt", b"x").document


@pytest.mark.parametrize(("extension", "content"), [
    ("pdf", b"<html>khong phai pdf</html>"),
    ("docx", b"PK\x03\x04 hong"),
])
def test_looks_like_rejects_fake_extension(extension, content):
    with pytest.raises(UploadRejected) as error:
        looks_like(extension, content)
    assert error.value.code == "file_content_mismatch"


def test_docx_zip_bomb_guard(monkeypatch):
    monkeypatch.setattr(documents, "MAX_DOCX_UNCOMPRESSED_BYTES", 100)
    with pytest.raises(UploadRejected, match="giải nén quá lớn"):
        looks_like("docx", docx(p("x" * 500)))


# --- PDF ---


def test_pdf_text_has_page_markers_and_vietnamese_text():
    result = pdf_text(FIXTURE.read_bytes())
    assert result.pages == 2 and not result.truncated
    assert result.text.startswith("--- Trang 1 ---\nBrief chiến dịch Tết 2027")
    assert "--- Trang 2 ---\nHướng dẫn thương hiệu" in result.text
    assert "đỏ son #C8102E" in result.text and result.chars == len(result.text)
    assert result.meta("pdf") == {"format": "pdf", "pages": 2, "chars": result.chars, "truncated": False}


def test_scanned_pdf_without_text_layer_is_accepted_with_empty_text():
    result = pdf_text(blank_pdf(pages=3))
    assert (result.text, result.pages, result.chars) == ("", 3, 0)


def test_pdf_with_open_password_is_rejected_but_permissions_only_pdf_is_read():
    with pytest.raises(UploadRejected) as error:
        pdf_text(blank_pdf(user_password="bi-mat", owner_password="chu"))
    assert error.value.code == "file_encrypted"
    assert pdf_text(blank_pdf(owner_password="chu")).pages == 1  # chỉ đặt quyền: mật khẩu người đọc rỗng


def test_broken_pdf_is_a_content_mismatch():
    with pytest.raises(UploadRejected) as error:
        pdf_text(b"%PDF-1.7\n1 0 obj << /Type /Catalog /Pages 9 0 R >> endobj\n%%EOF")
    assert error.value.code == "file_content_mismatch"


def test_pdf_text_is_capped(monkeypatch):
    monkeypatch.setattr(documents, "MAX_TEXT_CHARS", 40)
    result = pdf_text(FIXTURE.read_bytes())
    assert result.truncated and result.chars == 40


# --- DOCX ---


def test_docx_keeps_headings_lists_tables_and_skips_deleted_text():
    body = (p("Kế hoạch nội dung", style="Title") + p("Mục tiêu", style="u1") + p("Tăng đơn online", numbered=True)
            + p("Giữ khách cũ", numbered=True)
            + p("Kênh", style="Heading2")
            + '<w:p><w:r><w:t>Giữ </w:t></w:r><w:del><w:r><w:delText>bỏ đi</w:delText></w:r></w:del>'
              '<w:ins><w:r><w:t>thêm vào</w:t></w:r></w:ins><w:r><w:tab/><w:t>cuối</w:t></w:r></w:p>'
            + '<w:tbl><w:tr><w:tc>' + p("Kênh") + '</w:tc><w:tc>' + p("Ngân sách") + '</w:tc></w:tr>'
              '<w:tr><w:tc>' + p("TikTok") + '</w:tc><w:tc>' + p("5 | 6 triệu") + '</w:tc></w:tr></w:tbl>'
            + '<w:sdt><w:sdtContent>' + p("Trong khung nội dung") + '</w:sdtContent></w:sdt>'
            + p("   "))
    result = docx_text(docx(body, styles=STYLES, pages=4))
    assert result.text.split("\n\n") == [
        "# Kế hoạch nội dung", "# Mục tiêu", "- Tăng đơn online\n- Giữ khách cũ", "## Kênh", "Giữ thêm vào\tcuối",
        "| Kênh | Ngân sách |\n| TikTok | 5 / 6 triệu |", "Trong khung nội dung"]
    assert result.pages == 4 and not result.truncated


def test_docx_without_styles_or_app_props_still_reads():
    result = docx_text(docx(p("Chỉ một đoạn")))
    assert (result.text, result.pages) == ("Chỉ một đoạn", None)


def test_docx_with_doctype_is_rejected():
    with pytest.raises(UploadRejected, match="DOCTYPE"):
        docx_text(docx(p("x"), document_head='<!DOCTYPE w [<!ENTITY a "b">]>'))


def test_extract_text_dispatches_by_extension():
    assert extract_text("docx", docx(p("Xin chào"))).text == "Xin chào"
    with pytest.raises(ValueError):
        extract_text("txt", b"x")


# --- Process con có trần ---


def test_extract_runs_in_a_child_process_and_returns_text():
    result = document_text.extract("pdf", FIXTURE.read_bytes())
    assert result.pages == 2 and "Hướng dẫn thương hiệu" in result.text


def test_child_reports_structured_rejection():
    with pytest.raises(UploadRejected) as error:
        document_text.extract("pdf", blank_pdf(user_password="bi-mat"))
    assert error.value.code == "file_encrypted"


def test_timeout_and_crashed_child_are_unreadable(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 1)

    monkeypatch.setattr(document_text.subprocess, "run", timeout)
    with pytest.raises(UploadRejected) as error:
        document_text.extract("pdf", b"%PDF-1.7")
    assert error.value.code == "file_unreadable"

    monkeypatch.setattr(document_text.subprocess, "run",
                        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], -9, b"", b"killed"))
    with pytest.raises(UploadRejected) as error:
        document_text.extract("pdf", b"%PDF-1.7")
    assert error.value.code == "file_unreadable"


def test_child_env_carries_no_secrets(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    env = document_text._child_env()
    assert "OPENAI_API_KEY" not in env and env["PYTHONPATH"].endswith("backend")


def test_busy_when_all_slots_are_taken(monkeypatch):
    monkeypatch.setenv("CAI_DOCUMENT_TEXT_TIMEOUT_SECONDS", "1")
    slots = threading.BoundedSemaphore(1)
    slots.acquire()
    monkeypatch.setattr(document_text, "_SLOTS", slots)
    with pytest.raises(ApiError) as error:
        document_text.extract("pdf", FIXTURE.read_bytes())
    assert (error.value.status_code, error.value.code) == (503, "document_text_busy")


def test_document_text_settings_have_ceilings(monkeypatch):
    from runtime_config import (
        ConfigurationError,
        document_text_concurrency,
        document_text_timeout_seconds,
    )

    assert (document_text_timeout_seconds(), document_text_concurrency()) == (30, 2)
    monkeypatch.setenv("CAI_DOCUMENT_TEXT_TIMEOUT_SECONDS", "121")
    with pytest.raises(ConfigurationError):
        document_text_timeout_seconds()


# --- Mô tả cho model + đọc qua files_read ---


def test_describe_for_model_mentions_pages_chars_and_scans():
    assert describe_for_model("brief.pdf", "application/pdf", 22496, None,
                              {"format": "pdf", "pages": 2, "chars": 270, "truncated": False}) == \
        "brief.pdf (application/pdf, 22496 byte, 2 trang, 270 ký tự chữ)"
    assert "không có lớp chữ" in describe_for_model("scan.pdf", "application/pdf", 10, None,
                                                    {"format": "pdf", "pages": 1, "chars": 0, "truncated": False})


class DocumentStore:
    def __init__(self, rows, texts):
        self.rows, self.texts = rows, texts

    def visible_files(self, run_id):
        return list(self.rows)

    def content(self, file_id):
        return b"%PDF-1.7 \x00 nhi phan"

    def text(self, file_id):
        return self.texts[file_id]


def document_row(file_id, chars, *, truncated=False):
    return {"file_id": file_id, "conversation_id": "conv-1", "name": f"{file_id}.pdf", "kind": "text",
            "mime_type": "application/pdf", "size_bytes": 9_000_000, "sha256": "a" * 64, "table_meta": None,
            "text_meta": {"format": "pdf", "pages": 2, "chars": chars, "truncated": truncated}}


def test_files_read_reads_extracted_text_and_refuses_scans():
    store = DocumentStore([document_row("cf_doc", 30, truncated=True), document_row("cf_scan", 0)],
                          {"cf_doc": "--- Trang 1 ---\nGiọng văn ấm áp"})
    reader = FileReader(store, permits=lambda scope, source: True, max_chars=1000)
    read = reader.read_file(FileQuery(file_id="cf_doc"), run_id="r", scope_ref="s", call_id="c1")
    assert read.status == "ok" and read.evidence[0].excerpt == "--- Trang 1 ---\nGiọng văn ấm áp"
    assert any("tài liệu gốc dài hơn" in note for note in read.limitations)
    scan = reader.read_file(FileQuery(file_id="cf_scan"), run_id="r", scope_ref="s", call_id="c2")
    assert scan.status == "error" and "không có lớp chữ" in scan.error.message
    assert has_text(store.rows[0]) and not has_text(store.rows[1])
