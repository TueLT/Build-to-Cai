"""Tài liệu PDF/DOCX tải lên hội thoại (Spec 169) trên PostgreSQL + HTTP + kho blob thật: chữ được rút trong process con
lúc tải lên, lưu thành blob riêng (`text_sha256`, `text_meta`), agent đọc phần chữ (`PgRunAttachments.text`), tải về vẫn
là file gốc, GC giữ blob chữ, bản scan và PDF có mật khẩu được báo rõ."""

import io
import zipfile
from pathlib import Path

from pypdf import PdfWriter
from sqlalchemy import select
from test_effect_routing import api  # noqa: F401  (fixture `api`)
from test_file_upload_flow import (  # noqa: F401  (fixture `files_api`)
    ORG,
    OWNER,
    files_api,
    new_conversation,
    upload,
)

from persistence.blobs import default_blob_store, referenced_digests
from persistence.conversation_files import PgConversationFiles, PgRunAttachments
from persistence.schema import conversation_files

PDF = (Path(__file__).resolve().parents[1] / "fixtures" / "documents" / "brief-tet.pdf").read_bytes()
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def docx(*paragraphs: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
        archive.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
    return buffer.getvalue()


def pdf(*, password: str | None = None) -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    if password:
        writer.encrypt(user_password=password, algorithm="RC4-128")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_pdf_and_docx_upload_store_text_for_agents_and_keep_the_original(files_api, engine):  # noqa: F811
    client, headers = files_api
    conversation_id = new_conversation(client, headers)

    brief = upload(client, headers, conversation_id, "Brief Tết.pdf", PDF, "application/pdf")
    assert brief.status_code == 201, brief.text
    body = brief.json()
    assert (body["kind"], body["mime_type"], body["size_bytes"]) == ("text", "application/pdf", len(PDF))
    assert body["text_meta"]["format"] == "pdf" and body["text_meta"]["pages"] == 2
    assert body["text_meta"]["chars"] > 200 and body["text_meta"]["truncated"] is False

    guide = upload(client, headers, conversation_id, "huong-dan.docx", docx("Giọng văn ấm áp", "Màu đỏ son"), DOCX_MIME)
    assert guide.status_code == 201, guide.text
    assert guide.json()["text_meta"] == {"format": "docx", "pages": None, "chars": len("Giọng văn ấm áp\n\nMàu đỏ son"),
                                         "truncated": False}

    # Tải về là file gốc; agent đọc phần chữ.
    download = client.get(f"/api/v1/files/{body['file_id']}/content", headers=headers(OWNER))
    assert download.status_code == 200 and download.content == PDF
    assert download.headers["content-disposition"].startswith("attachment;")
    reader = PgRunAttachments(engine)
    text = reader.text(body["file_id"])
    assert text.startswith("--- Trang 1 ---\nBrief chiến dịch Tết 2027") and "đỏ son #C8102E" in text
    assert reader.text(guide.json()["file_id"]) == "Giọng văn ấm áp\n\nMàu đỏ son"
    assert PgConversationFiles(engine).text(ORG, body["file_id"]) == text

    with engine.connect() as conn:
        row = conn.execute(select(conversation_files).where(
            conversation_files.c.file_id == body["file_id"])).mappings().one()
        # Blob chữ riêng, cùng org; GC coi là được trỏ tới.
        assert row["text_sha256"] and row["text_sha256"] != row["sha256"]
        assert referenced_digests(conn, ORG, [row["text_sha256"]]) == {row["text_sha256"]}
    assert default_blob_store().get(ORG, row["text_sha256"]).decode("utf-8") == text
    listed = client.get(f"/api/v1/conversations/{conversation_id}/files", headers=headers(OWNER)).json()["items"]
    assert {item["name"]: item["text_meta"]["format"] for item in listed} == {"Brief Tết.pdf": "pdf",
                                                                             "huong-dan.docx": "docx"}


def test_scanned_encrypted_and_fake_documents(files_api, engine):  # noqa: F811
    client, headers = files_api
    conversation_id = new_conversation(client, headers)

    scan = upload(client, headers, conversation_id, "scan.pdf", pdf(), "application/pdf")
    assert scan.status_code == 201 and scan.json()["text_meta"]["chars"] == 0
    with engine.connect() as conn:
        assert conn.execute(select(conversation_files.c.text_sha256).where(
            conversation_files.c.file_id == scan.json()["file_id"])).scalar() is None
    assert PgRunAttachments(engine).text(scan.json()["file_id"]) == ""  # không decode byte PDF thành "chữ"

    locked = upload(client, headers, conversation_id, "khoa.pdf", pdf(password="bi-mat"), "application/pdf")
    assert (locked.status_code, locked.json()["code"]) == (422, "file_encrypted")
    fake = upload(client, headers, conversation_id, "gia.docx", b"PK\x03\x04 khong phai docx", DOCX_MIME)
    assert (fake.status_code, fake.json()["code"]) == (422, "file_content_mismatch")
    broken = upload(client, headers, conversation_id, "hong.pdf", b"%PDF-1.7\n%%EOF", "application/pdf")
    assert (broken.status_code, broken.json()["code"]) == (422, "file_content_mismatch")
