"""Tool ghi của MCP server Google (Spec 023): chế độ fake qua MCP thật + backend Google thật với HTTP giả.

Fake: dữ liệu tổng hợp `tools/mcp_google/fixtures/drive.json` (bản sao trong bộ nhớ của server phiên test, `reset()`
trước/sau mỗi test), gọi qua client/egress guard của cAI với `_meta` mang idempotency key như gate ghi của Spec 022.
Backend Google thật chỉ kiểm với opener giả: không có lời gọi mạng nào tới Google.
"""

import json
import urllib.error
import urllib.parse
from io import BytesIO

import pytest

from integrations.mcp_client import IDEMPOTENCY_META_KEY, McpSettings, call_tool, resolve_server, result_text
from template.connectors import McpParams
from tests.mcp_support import GOOGLE_TOKEN_ENV, link_fake_account, load_google_server

server = load_google_server()
backend_module = server.sys.modules["google_backend"]
oauth_module = server.sys.modules["oauth"]
SETTINGS = McpSettings(timeout_seconds=10, max_response_bytes=1_000_000, max_output_chars=8000)
PARAMS = McpParams(server_ref="directory:google-workspace", remote_tool="sheets_append_values", risk_tier="W",
                   auth_ref=f"env:{GOOGLE_TOKEN_ENV}")
ORG = "org-google-write"
SHEET = "fake-sheet-nhat-ky-xu-ly"
ROW = [["TCK-1002", "dong_ticket", "Đã đóng sau khi duyệt (tổng hợp)"]]


@pytest.fixture(autouse=True)
def fresh(google_fake_server):
    """Org của test đã kết nối tài khoản giả đủ scope; dữ liệu fake về ban đầu trước và sau mỗi test."""
    google_fake_server.workspace.data.reset()
    assert link_fake_account(google_fake_server, ORG).status_code == 303
    yield google_fake_server.workspace.data
    google_fake_server.workspace.data.reset()
    google_fake_server.workspace.fake_client.granted_scopes = (*backend_module.SCOPES, *backend_module.WRITE_SCOPES)


def call(tool, args, *, key=None, org=ORG):
    target = resolve_server(PARAMS, environment="test", org_id=org)
    result = call_tool(target, SETTINGS, tool, args, meta={IDEMPOTENCY_META_KEY: key} if key else None)
    text, _ = result_text(result)
    return result.is_error, json.loads(text)


def append(values=ROW, *, key=None, sheet=SHEET, org=ORG):
    return call("sheets_append_values", {"spreadsheet_id": sheet, "range": "Nhật ký!A:C",
                                         "values": json.dumps(values, ensure_ascii=False)}, key=key, org=org)


def rows(sheet=SHEET, a1="Nhật ký"):
    error, body = call("sheets_read", {"spreadsheet_id": sheet, "range": a1})
    assert not error, body
    return body["values"]


# --- Fake qua MCP ---


def test_append_writes_raw_rows_once_per_idempotency_key(fresh, google_fake_server):
    error, body = append(key="effect-key-1")
    assert not error and (body["updated_rows"], body["updated_cells"]) == (1, 3)
    assert body["updated_range"] == "Nhật ký!A3:C3" and body["spreadsheet_id"] == SHEET and "replayed" not in body
    assert rows()[-1] == ROW[0] and fresh.write_count(SHEET) == 1
    # Cùng khóa (effect_key) → kết quả cũ, không ghi lần hai.
    error, again = append(key="effect-key-1")
    assert not error and again["replayed"] is True and again["updated_range"] == body["updated_range"]
    assert fresh.write_count(SHEET) == 1 and len(rows()) == 3
    # Cùng khóa, đối số khác → từ chối, không ghi.
    error, conflict = append([["TCK-9999", "x", "y"]], key="effect-key-1")
    assert error and conflict["error"]["code"] == "idempotency_conflict" and fresh.write_count() == 1
    # Khóa của org khác là khóa khác.
    other = "org-google-write-b"
    assert link_fake_account(google_fake_server, other).status_code == 303
    assert not append(key="effect-key-1", org=other)[0] and fresh.write_count() == 2
    # Không có khóa: mỗi lời gọi là một lần ghi.
    assert not append()[0] and fresh.write_count() == 3


def test_formula_like_value_is_written_as_text(fresh):
    error, _ = append([["=IMPORTXML(\"https://example.invalid\")", "x", "y"]])
    assert not error and rows()[-1][0] == "=IMPORTXML(\"https://example.invalid\")"
    assert not rows()[-1][0].startswith("#")  # fake lưu nguyên văn; backend thật gửi valueInputOption=RAW


def test_update_overwrites_bounded_range_and_returns_previous_values_to_restore(fresh):
    before = rows()
    error, body = call("sheets_update_values", {"spreadsheet_id": SHEET, "range": "Nhật ký!B2",
                                                "values": json.dumps([["dong_ticket", "Ghi chú mới"]])}, key="k-up")
    assert not error, body
    assert body["range"] == "Nhật ký!B2:C2" and body["previous_values"] == [["kiem_tra", "Đã kiểm tra IP tĩnh (tổng hợp)"]]
    assert rows()[1] == ["TCK-1001", "dong_ticket", "Ghi chú mới"] and "restore_hint" in body
    # Khôi phục bằng previous_values (con người, qua một effect khác).
    error, _ = call("sheets_update_values", {"spreadsheet_id": SHEET, "range": body["range"],
                                             "values": json.dumps(body["previous_values"], ensure_ascii=False)})
    assert not error and rows() == before
    # Ô trống trong range cũ được trả về rỗng (khôi phục ghi cả ô trống).
    error, empty = call("sheets_update_values", {"spreadsheet_id": SHEET, "range": "Nhật ký!D1:E2",
                                                 "values": json.dumps([["a"]])})
    assert not error and empty["previous_values"] == [["", ""], ["", ""]]


@pytest.mark.parametrize("a1, values, message", [
    ("Nhật ký!A:C", [["x"]], "ô cụ thể"),
    ("Nhật ký", [["x"]], "ô cụ thể"),
    ("Nhật ký!B2:B2", [["x", "y"]], "không nằm trong range"),
    ("Nhật ký!A1:Z100", [["x"]], "tối đa 200"),
    ("Nhật ký!C3:A1", [["x"]], "ô cuối"),
])
def test_update_rejects_unbounded_or_oversized_ranges_without_writing(fresh, a1, values, message):
    error, body = call("sheets_update_values", {"spreadsheet_id": SHEET, "range": a1, "values": json.dumps(values)})
    assert error and body["error"]["code"] == "invalid_argument" and message in body["error"]["message"]
    assert fresh.write_count() == 0


@pytest.mark.parametrize("values, message", [
    ("không phải json", "chuỗi JSON"),
    (json.dumps({"a": 1}), "mảng các dòng"),
    (json.dumps([[]]), "mảng các dòng"),
    (json.dumps([[{"a": 1}]]), "chỉ nhận string"),
    (json.dumps([["x"]] * 101), "tối đa 100"),
    (json.dumps([["x" * 1001]]), "dài hơn 1000"),
])
def test_append_rejects_invalid_values_without_writing(fresh, values, message):
    error, body = call("sheets_append_values", {"spreadsheet_id": SHEET, "range": "Nhật ký", "values": values})
    assert error and body["error"]["code"] == "invalid_argument" and message in body["error"]["message"]
    assert fresh.write_count() == 0


def test_viewer_only_file_and_non_sheet_are_refused(fresh):
    error, body = append(sheet="fake-sheet-ticket-tuan")  # fixture: tài khoản chỉ có quyền xem
    assert error and body["error"]["code"] == "permission_denied" and "Editor" in body["error"]["message"]
    error, body = append(sheet="fake-doc-quy-trinh-may-in")
    assert error and body["error"]["code"] == "unsupported_file_type"
    error, body = append(sheet="khong-co")
    assert error and body["error"]["code"] == "not_found"
    assert fresh.write_count() == 0


def test_create_document_spreadsheet_and_text_files(fresh):
    error, doc = call("drive_create_file", {"name": "Báo cáo ca trực (tổng hợp)", "folder_id": "fake-folder-bao-cao-agent",
                                            "content": "Ca trực: không có sự cố (tổng hợp).", "kind": "document"},
                      key="k-doc")
    assert not error and (doc["kind"], doc["folder_id"], doc["mime_type"]) == (
        "document", "fake-folder-bao-cao-agent", backend_module.DOC_MIME)
    error, read = call("drive_read", {"file_id": doc["file_id"]})
    assert not error and read["content"] == "Ca trực: không có sự cố (tổng hợp)."
    assert call("drive_create_file", {"name": "Báo cáo ca trực (tổng hợp)", "folder_id": "fake-folder-bao-cao-agent",
                                      "content": "Ca trực: không có sự cố (tổng hợp).", "kind": "document"},
                key="k-doc")[1]["replayed"] is True and fresh.write_count() == 1

    grid = [["ma", "so_lan"], ["TCK-1001", 3], ["TCK-1002", True]]
    error, sheet = call("drive_create_file", {"name": "Bảng mới (tổng hợp)", "folder_id": "",
                                              "content": json.dumps(grid), "kind": "spreadsheet"})
    assert not error and sheet["folder_id"] is None and sheet["mime_type"] == backend_module.SHEET_MIME
    assert rows(sheet["file_id"], "Sheet1") == [["ma", "so_lan"], ["TCK-1001", "3"], ["TCK-1002", "TRUE"]]
    error, text = call("drive_create_file", {"name": "ghi-chu.txt", "folder_id": "", "content": "x", "kind": "text"})
    assert not error and text["mime_type"] == "text/plain" and fresh.write_count() == 3


def test_create_file_folder_and_argument_errors(fresh):
    base = {"name": "Tệp (tổng hợp)", "content": "x", "kind": "document"}
    # Thư mục mà scope drive.file không thấy (không do app tạo) → lỗi rõ ràng, không tạo ở chỗ khác.
    error, body = call("drive_create_file", base | {"folder_id": "fake-folder-phong-ban"})
    assert error and body["error"]["code"] == "folder_not_accessible"
    error, body = call("drive_create_file", base | {"folder_id": "fake-doc-quy-trinh-may-in"})
    assert error and body["error"]["code"] == "folder_not_accessible"
    error, body = call("drive_create_file", base | {"folder_id": "../x"})
    assert error and body["error"]["code"] == "invalid_argument"
    error, body = call("drive_create_file", base | {"folder_id": "", "kind": "spreadsheet", "content": "a,b"})
    assert error and body["error"]["code"] == "invalid_argument"
    assert call_tool(resolve_server(PARAMS, environment="test", org_id=ORG), SETTINGS, "drive_create_file",
                     base | {"folder_id": "", "kind": "pdf"}).is_error  # ngoài enum của inputSchema
    assert fresh.write_count() == 0


def test_connection_without_write_scope_refuses_writes_but_still_reads(fresh, google_fake_server):
    """Org kết nối với scope cũ (chỉ đọc) hoặc bỏ chọn quyền ghi: tool ghi → `insufficient_scope`, đọc vẫn chạy."""
    old = "org-google-read-only"
    google_fake_server.workspace.fake_client.granted_scopes = backend_module.SCOPES
    assert link_fake_account(google_fake_server, old).status_code == 303
    status = google_fake_server.workspace.status(old)
    assert (status["status"], status["write_access"]) == ("connected", False)
    error, body = append(org=old, key="k-old")
    assert error and body["error"]["code"] == "insufficient_scope" and "kết nối lại" in body["error"]["message"]
    assert not call("drive_search", {"query": "máy in", "max_results": 3}, org=old)[0]
    # Bản ghi của Spec 018 (không có `scopes`) cũng chỉ là quyền đọc.
    record = google_fake_server.accounts.store.get(old)
    google_fake_server.accounts.store.put(old, {key: value for key, value in record.items() if key != "scopes"})
    assert append(org=old)[1]["error"]["code"] == "insufficient_scope"
    assert fresh.write_count() == 0
    # Kết nối lại, cho phép quyền ghi → ghi được (khóa cũ chưa ghi gì nên không bị coi là trùng).
    google_fake_server.workspace.fake_client.granted_scopes = (*backend_module.SCOPES, *backend_module.WRITE_SCOPES)
    assert link_fake_account(google_fake_server, old).status_code == 303
    assert google_fake_server.workspace.status(old)["write_access"] is True
    assert not append(org=old, key="k-old")[0] and fresh.write_count() == 1


def test_not_connected_org_cannot_write(fresh):
    error, body = append(org="org-google-chua-ket-noi")
    assert error and body["error"]["code"] == "google_not_connected" and fresh.write_count() == 0


def test_write_ledger_expires_and_bounds_entries():
    now = [0.0]
    ledger = server.WriteLedger(max_entries=2, ttl_seconds=10, clock=lambda: now[0])
    calls = []

    def write():
        calls.append(1)
        return {"n": len(calls)}

    assert not ledger.run("org", None, "a", "f", write).is_error and len(calls) == 1
    assert json.loads(ledger.run("org", None, "a", "f", write).content[0].text) == {"n": 1, "replayed": True}
    ledger.run("org", None, "b", "f", write)
    ledger.run("org", None, "c", "f", write)  # vượt 2 mục → bỏ mục cũ nhất ("a")
    assert len(calls) == 3
    ledger.run("org", None, "a", "f", write)
    assert len(calls) == 4
    now[0] = 11  # hết hạn
    ledger.run("org", None, "c", "f", write)
    assert len(calls) == 5
    # Lỗi không được nhớ: lần sau cùng khóa vẫn thử ghi.
    with pytest.raises(backend_module.BackendError):
        ledger.run("org", None, "e", "f", lambda: (_ for _ in ()).throw(backend_module.BackendError("google_error", "x")))
    ledger.run("org", None, "e", "f", write)
    assert len(calls) == 6


# --- Backend Google thật, HTTP giả (không gọi mạng) ---


class _Response(BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Token:
    def get(self):
        return "tok-w"


class FakeHttp:
    def __init__(self, reply):
        self.reply = reply
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        if isinstance(self.reply, tuple):
            status, body = self.reply
            raise urllib.error.HTTPError(request.full_url, status, "err", {}, BytesIO(json.dumps(body).encode()))
        return _Response(json.dumps(self.reply).encode())


def test_google_backend_append_and_update_use_raw_input():
    http = FakeHttp({"updates": {"updatedRange": "Nhật ký!A3:C3", "updatedRows": 1, "updatedColumns": 3,
                                 "updatedCells": 3}})
    api = backend_module.GoogleApiBackend(_Token(), opener=http)
    assert api.append_values("s1", "Nhật ký!A:C", ROW) == {"updated_range": "Nhật ký!A3:C3", "updated_rows": 1,
                                                          "updated_columns": 3, "updated_cells": 3}
    request = http.requests[-1]
    url = urllib.parse.urlsplit(request.full_url)
    assert request.get_method() == "POST" and url.path.endswith("/values/Nh%E1%BA%ADt%20k%C3%BD%21A%3AC:append")
    assert dict(urllib.parse.parse_qsl(url.query)) == {"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"}
    assert json.loads(request.data) == {"values": ROW} and request.get_header("Authorization") == "Bearer tok-w"

    http.reply = {"updatedRange": "Nhật ký!B2:C2", "updatedRows": 1, "updatedColumns": 2, "updatedCells": 2}
    assert api.update_values("s1", "Nhật ký!B2:C2", [["a", "b"]])["updated_cells"] == 2
    request = http.requests[-1]
    assert request.get_method() == "PUT" and request.full_url.endswith("?valueInputOption=RAW")
    assert json.loads(request.data)["values"] == [["a", "b"]]


def test_google_backend_create_file_multipart_with_parent():
    http = FakeHttp({"id": "new-1", "name": "Báo cáo", "mimeType": backend_module.DOC_MIME,
                     "modifiedTime": "2026-09-29T00:00:00Z", "webViewLink": "https://docs.example.invalid/new-1"})
    api = backend_module.GoogleApiBackend(_Token(), opener=http)
    created = api.create_file("Báo cáo", backend_module.DOC_MIME, "text/plain; charset=UTF-8", "nội dung".encode(), "folder-1")
    assert created["file_id"] == "new-1"
    request = http.requests[-1]
    assert request.full_url.startswith(backend_module.DRIVE_UPLOAD_URL + "?uploadType=multipart")
    assert request.get_header("Content-type").startswith("multipart/related; boundary=")
    body = request.data.decode("utf-8")
    assert '"parents": ["folder-1"]' in body and '"mimeType": "application/vnd.google-apps.document"' in body
    assert "nội dung" in body


@pytest.mark.parametrize("status, body, folder, code", [
    (403, {"error": {"status": "PERMISSION_DENIED", "message": "Request had insufficient authentication scopes.",
                     "details": [{"reason": "ACCESS_TOKEN_SCOPE_INSUFFICIENT"}]}}, None, "insufficient_scope"),
    (403, {"error": {"errors": [{"reason": "insufficientFilePermissions"}],
                     "message": "The user does not have sufficient permissions for this file."}}, None,
     "permission_denied"),
    (404, {"error": {"message": "File not found: folder-1."}}, "folder-1", "folder_not_accessible"),
    (404, {"error": {"message": "Requested entity was not found."}}, None, "not_found"),
    (400, {"error": {"message": "Unable to parse range"}}, None, "invalid_argument"),
    (429, {"error": {"message": "Quota exceeded"}}, None, "rate_limited"),
    (401, {"error": {"message": "Invalid Credentials"}}, None, "google_reauth_required"),
    (500, {}, None, "google_error"),
])
def test_google_backend_maps_write_errors(status, body, folder, code):
    api = backend_module.GoogleApiBackend(_Token(), opener=FakeHttp((status, body)))
    with pytest.raises(backend_module.BackendError) as failure:
        if folder:
            api.create_file("x", "text/plain", "text/plain", b"x", folder)
        else:
            api.append_values("s1", "A:C", ROW)
    assert failure.value.code == code
    assert "tok-w" not in failure.value.message and "Request had" not in failure.value.message


def test_oauth_exchange_keeps_optional_write_scopes():
    """Màn đồng ý cho bỏ chọn quyền ghi: vẫn kết nối (đọc), lưu scope đã cấp; `spreadsheets` thay được `.readonly`."""
    def exchange(scope):
        payload = {"access_token": "at", "refresh_token": "rt", "scope": scope,
                   "id_token": "h." + _b64({"email": "agent@example.test"}) + ".s"}
        client = oauth_module.GoogleOAuthClient("c", "s", "http://127.0.0.1:8766/oauth/callback",
                                                opener=lambda request, timeout: _Response(json.dumps(payload).encode()))
        return client.exchange("code", "v" * 64)

    read = " ".join(backend_module.SCOPES)
    assert exchange(f"openid email {read}")[2] == tuple(sorted(backend_module.SCOPES))
    full = exchange(f"openid email {read} {' '.join(backend_module.WRITE_SCOPES)}")[2]
    assert set(full) == set(backend_module.SCOPES + backend_module.WRITE_SCOPES)
    upgraded = exchange("openid email https://www.googleapis.com/auth/drive.readonly "
                        + " ".join(backend_module.WRITE_SCOPES))[2]
    assert oauth_module.has_write_scopes({"scopes": list(upgraded)})
    assert not oauth_module.has_write_scopes({}) and not oauth_module.has_write_scopes({"scopes": list(backend_module.SCOPES)})


def _b64(claims):
    import base64
    return base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
