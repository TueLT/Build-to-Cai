"""Xem trước file hội thoại (Spec 140 §8b, CV-12) trên PostgreSQL + HTTP + kho blob thật, Template test `_sample_files`:
bảng trả cột và dòng đầu đã lưu, chữ/tài liệu trả ký tự đầu (tài liệu agent tạo được rút chữ lúc xem), ảnh/HTML để web
tự hiện, loại khác chỉ tải về; quyền như tải về (người ngoài 403, file đã xóa 410). File đều tổng hợp."""

import json
import uuid

from sqlalchemy import insert
from test_conversation_files_store import seed_run
from test_document_upload import DOCX_MIME, docx
from test_effect_routing import api  # noqa: F401  (fixture `api`)
from test_file_upload_flow import (  # noqa: F401  (fixture `files_api`)
    ADMIN,
    ORG,
    OTHER,
    OWNER,
    PNG,
    files_api,
    new_conversation,
    upload,
)

from persistence.sandbox import PgRunConversationFiles
from persistence.schema import execution_scopes
from task_services.files import PREVIEW_TEXT_CHARS

CSV = "kho,so_luong\n" + "".join(f"kho-{index},{index}\n" for index in range(30))


def preview(client, headers, file_id, user=OWNER):
    return client.get(f"/api/v1/files/{file_id}/preview", headers=headers(user))


def test_preview_of_uploaded_files_by_kind_with_download_permissions(files_api):
    client, headers = files_api
    conversation_id = new_conversation(client, headers)
    ids = {name: upload(client, headers, conversation_id, name, content, mime).json()["file_id"]
           for name, content, mime in [
               ("ton-kho.csv", CSV.encode(), "text/csv"),
               ("ghi-chu.md", ("# Kiểm kê\n" + "x" * (PREVIEW_TEXT_CHARS + 50)).encode(), "text/markdown"),
               ("cau-hinh.json", json.dumps({"kho": "kho-a", "so_luong": 10}).encode(), "application/json"),
               ("anh.png", PNG, "image/png"),
               ("bien-ban.docx", docx("Biên bản kiểm kê kho-a", "Thiếu 3 thùng"), DOCX_MIME),
           ]}

    table = preview(client, headers, ids["ton-kho.csv"]).json()
    assert (table["preview"], table["kind"], table["name"]) == ("table", "table", "ton-kho.csv")
    assert table["table"]["columns"] == ["kho", "so_luong"]
    assert (table["table"]["row_count"], table["table"]["column_count"]) == (30, 2)
    assert len(table["table"]["rows"]) == 20 and table["table"]["rows"][0] == ["kho-0", "0"]
    assert table["text"] is None

    markdown = preview(client, headers, ids["ghi-chu.md"]).json()
    assert (markdown["preview"], markdown["text"]["format"]) == ("text", "markdown")
    assert markdown["text"]["content"].startswith("# Kiểm kê\n")
    assert len(markdown["text"]["content"]) == PREVIEW_TEXT_CHARS and markdown["text"]["truncated"] is True
    assert markdown["text"]["chars"] == PREVIEW_TEXT_CHARS + 50 + len("# Kiểm kê\n")

    data = preview(client, headers, ids["cau-hinh.json"]).json()
    assert (data["preview"], data["text"]["format"], data["text"]["truncated"]) == ("text", "json", False)
    assert json.loads(data["text"]["content"]) == {"kho": "kho-a", "so_luong": 10}

    assert preview(client, headers, ids["anh.png"]).json()["preview"] == "image"

    # Tài liệu tải lên: chữ đã rút lúc tải lên (Spec 169).
    document = preview(client, headers, ids["bien-ban.docx"]).json()
    assert (document["preview"], document["text"]["format"]) == ("text", "plain")
    assert "Biên bản kiểm kê kho-a" in document["text"]["content"] and "Thiếu 3 thùng" in document["text"]["content"]

    # Quyền như tải về: người không đọc được hội thoại 403; file đã xóa 410.
    assert preview(client, headers, ids["ton-kho.csv"], user=OTHER).status_code == 403
    assert client.delete(f"/api/v1/files/{ids['ton-kho.csv']}", headers=headers(ADMIN)).status_code == 200
    gone = preview(client, headers, ids["ton-kho.csv"])
    assert (gone.status_code, gone.json()["code"]) == (410, "file_deleted")
    assert client.get("/api/v1/files/file_khong_co/preview", headers=headers(OWNER)).status_code == 404


def test_preview_of_agent_made_files(files_api, engine):
    client, headers = files_api
    conversation_id = new_conversation(client, headers)
    scope = f"scope-pv-{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(insert(execution_scopes).values(scope_ref=scope, org_id=ORG, initiator_user_id=OWNER))
    run_id = seed_run(engine, {"org": ORG, "user": OWNER, "scope": scope, "conversation": conversation_id},
                      agent="file-lead", status="succeeded")
    files = PgRunConversationFiles(engine, max_file_bytes=100_000, max_saved_per_run=10)
    save = lambda name, content: files.save(run_id=run_id, agent_id="file-lead", name=name, content=content,  # noqa: E731
                                            sources=[])["file_id"]

    report = preview(client, headers, save("bao-cao.docx", docx("Báo cáo tồn kho tuần", "kho-a thiếu 3 thùng"))).json()
    assert (report["kind"], report["preview"]) == ("file", "text")
    assert "Báo cáo tồn kho tuần" in report["text"]["content"]

    table = preview(client, headers, save("tong-hop.csv", CSV.encode())).json()
    assert (table["preview"], table["table"]["row_count"]) == ("table", 30)

    code = preview(client, headers, save("phan-tich.py", b"import pandas as pd\nprint(1)\n")).json()
    assert (code["preview"], code["text"]["format"]) == ("text", "plain")
    assert code["text"]["content"].startswith("import pandas")

    page = preview(client, headers, save("the.html", b"<!doctype html><p>ok</p>")).json()
    assert page["preview"] == "html"
    # Byte không phải chữ, không phải loại biết hiện: chỉ tải về.
    assert preview(client, headers, save("du-lieu.bin", b"\x00\x01\x02")).json()["preview"] == "none"
    # Người ngoài hội thoại riêng: không xem trước được file agent tạo.
    assert preview(client, headers, save("mat.md", b"# mat"), user=OTHER).status_code == 403
