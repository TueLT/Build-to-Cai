"""MCP server Google Drive/Sheets (Spec 016 §1, acceptance 1): chế độ fake qua MCP thật + backend thật với HTTP giả.

Fake: dữ liệu tổng hợp `tools/mcp_google/fixtures/drive.json`, gọi qua client/egress guard của cAI
(`server_ref: directory:google-workspace` của danh mục phiên test, bearer `auth_ref` + header org; org của test đã
đi luồng OAuth giả — Spec 018). Backend Google thật chỉ được kiểm với opener giả: không có lời gọi mạng nào tới
Google trong test. Luồng OAuth, bearer, cách ly org: `test_mcp_google_oauth.py`.
"""

import json
import urllib.error
from io import BytesIO

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from integrations.mcp_client import McpSettings, call_tool, list_tools, resolve_server, result_text, tool_annotations
from template.connectors import McpParams
from tests.mcp_support import GOOGLE_TOKEN_ENV, link_fake_account, load_google_server

server = load_google_server()
backend_module = server.sys.modules["google_backend"]
SETTINGS = McpSettings(timeout_seconds=10, max_response_bytes=1_000_000, max_output_chars=8000)
PARAMS = McpParams(server_ref="directory:google-workspace", remote_tool="drive_search", risk_tier="RX",
                   auth_ref=f"env:{GOOGLE_TOKEN_ENV}")
ORG = "org-google-unit"


@pytest.fixture(scope="module", autouse=True)
def linked(google_fake_server):
    """Org của test đã kết nối tài khoản giả (luồng OAuth giả của server)."""
    assert link_fake_account(google_fake_server, ORG).status_code == 303


def target():
    return resolve_server(PARAMS, environment="test", org_id=ORG)


def call(tool, args):
    result = call_tool(target(), SETTINGS, tool, args)
    text, _ = result_text(result)
    return result.is_error, json.loads(text)


# --- Fake qua MCP ---


READ_TOOLS = {"drive_search", "drive_read", "sheets_read", "sheets_export",
              "calendar_list_calendars", "calendar_list_events",
              # Spec 032: liệt kê thư mục, toàn văn cho corpus, bố cục Sheet, xem trước tool ghi.
              "drive_list", "drive_export_text", "sheets_describe", "sheets_read_rendered", "sheets_preview_write"}
WRITE_TOOLS = {"sheets_append_rows", "sheets_update_cells", "drive_create_file",
               "sheets_insert_rows", "sheets_delete_rows", "sheets_format_cells", "sheets_set_note",
               "calendar_create_event", "calendar_update_event", "calendar_delete_event"}
# Họ cá nhân (Spec 032): mỗi tool org có một bản personal_ * trên cùng server.
PERSONAL_TOOLS = {f"personal_{name}" for name in READ_TOOLS | WRITE_TOOLS}
# Spec 130 §3: tool liệt kê tài khoản đã kết nối (chỉ có ở chế độ OAuth/fake trên connector kit).
ACCOUNT_TOOLS = {"google_list_accounts", "personal_google_list_accounts"}
# Tool đè/xóa khai destructiveHint (Spec 023/032).
DESTRUCTIVE_TOOLS = {"sheets_update_cells", "sheets_delete_rows", "calendar_update_event", "calendar_delete_event"}


def test_read_only_tools_and_write_tools_per_family(google_fake_server):
    tools = {tool.name: tool for tool in list_tools(target(), SETTINGS)}
    assert set(tools) == READ_TOOLS | WRITE_TOOLS | PERSONAL_TOOLS | ACCOUNT_TOOLS
    assert len(tools) == 44  # 21 tool org + 21 tool personal (Spec 032/033) + 2 tool liệt kê tài khoản (Spec 130)
    for name, tool in tools.items():
        annotations = tool_annotations(tool)
        base = name.removeprefix("personal_")
        read_family = (name in READ_TOOLS or name in ACCOUNT_TOOLS
                       or (name.startswith("personal_") and base in READ_TOOLS))
        # Tool ghi (Spec 023/032): readOnlyHint false; tool đè/xóa khai destructiveHint.
        assert annotations["readOnlyHint"] is read_family
        assert annotations["destructiveHint"] is (base in DESTRUCTIVE_TOOLS)
        # inputSchema nằm trong tập con cAI nhận được (không default, không lồng).
        assert tool.input_schema["type"] == "object" and "default" not in json.dumps(tool.input_schema)


def test_drive_search_returns_stable_source_ids(google_fake_server):
    error, body = call("drive_search", {"query": "máy in", "max_results": 5})
    assert not error and body["truncated"] is False
    (item,) = body["files"]
    assert item["file_id"] == "fake-doc-quy-trinh-may-in"
    assert item["source_id"] == "gdrive:fake-doc-quy-trinh-may-in@2026-09-01T08:00:00.000Z"
    assert {"name", "mime_type", "modified_time", "link"} <= set(item)
    error, many = call("drive_search", {"query": "tổng hợp", "max_results": 2})
    assert not error and len(many["files"]) == 2 and many["truncated"] is True


def test_drive_read_document_sheet_text_and_unsupported(google_fake_server):
    error, doc = call("drive_read", {"file_id": "fake-doc-quy-trinh-may-in"})
    assert not error and doc["kind"] == "document" and "IP tĩnh" in doc["content"] and doc["truncated"] is False
    assert doc["source_id"].startswith("gdrive:fake-doc-quy-trinh-may-in@")
    error, sheet = call("drive_read", {"file_id": "fake-sheet-ticket-tuan"})
    assert not error and sheet["kind"] == "spreadsheet"
    assert [s["title"] for s in sheet["sheets"]] == ["Tuần 38", "Ghi chú"]
    assert sheet["sheets"][0]["values"][1][0] == "TCK-1001"
    error, text = call("drive_read", {"file_id": "fake-md-huong-dan-wifi"})
    assert not error and text["kind"] == "text" and "CAI-GUEST-DEMO" in text["content"]
    error, pdf = call("drive_read", {"file_id": "fake-pdf-hop-dong"})
    assert error and pdf["error"]["code"] == "unsupported_file_type"
    error, missing = call("drive_read", {"file_id": "khong-co"})
    assert error and missing["error"]["code"] == "not_found"
    error, bad = call("drive_read", {"file_id": "../etc/passwd"})
    assert error and bad["error"]["code"] == "invalid_argument"


def test_caps_truncate_and_report(google_fake_server):
    error, long_doc = call("drive_read", {"file_id": "fake-doc-nhat-ky-dai"})
    assert not error and long_doc["truncated"] is True and len(long_doc["content"]) == server.MAX_TEXT_CHARS
    error, big = call("drive_read", {"file_id": "fake-sheet-lon"})
    assert not error and big["truncated"] is True
    assert sum(len(row) for sheet in big["sheets"] for row in sheet["values"]) == server.MAX_CELLS
    error, cells = call("sheets_read", {"spreadsheet_id": "fake-sheet-lon", "range": "Dữ liệu"})
    assert not error and cells["truncated"] is True


def test_sheets_read_range_with_source_id(google_fake_server):
    error, body = call("sheets_read", {"spreadsheet_id": "fake-sheet-ticket-tuan", "range": "'Tuần 38'!A1:C2"})
    assert not error and body["values"] == [["ma_ticket", "tieu_de", "so_lan_lap"],
                                            ["TCK-1001", "Máy in mạng tầng 3 mất kết nối", "3"]]
    assert body["source_id"] == "gsheets:fake-sheet-ticket-tuan@2026-09-20T09:30:00.000Z#'Tuần 38'!A1:C2"
    assert body["truncated"] is False
    error, not_sheet = call("sheets_read", {"spreadsheet_id": "fake-doc-quy-trinh-may-in", "range": "A1:B2"})
    assert error and not_sheet["error"]["code"] == "unsupported_file_type"


def _csv_rows(text):
    import csv
    import io

    return list(csv.reader(io.StringIO(text)))


def test_sheets_export_returns_full_csv_without_cell_cap(google_fake_server):
    """Spec 024 §2: CSV đầy đủ của một sheet (không cắt 500 ô như sheets_read) để lưu thành file của run."""
    result = call_tool(target(), SETTINGS, "sheets_export", {"spreadsheet_id": "fake-sheet-lon", "sheet": ""})
    text, _ = result_text(result)
    assert not result.is_error
    rows = _csv_rows(text)
    assert sum(len(row) for row in rows) > server.MAX_CELLS  # sheets_read bị cắt ở MAX_CELLS; export thì không
    _, capped = call("sheets_read", {"spreadsheet_id": "fake-sheet-lon", "range": "Dữ liệu"})
    assert rows[: len(capped["values"]) - 1] == [[str(cell) for cell in row] for row in capped["values"][:-1]]
    # Tên sheet cụ thể; sheet không có hoặc file không phải Sheets → lỗi có cấu trúc.
    named = call_tool(target(), SETTINGS, "sheets_export", {"spreadsheet_id": "fake-sheet-ticket-tuan", "sheet": "Tuần 38"})
    named_rows = _csv_rows(result_text(named)[0])
    assert named_rows[0][:3] == ["ma_ticket", "tieu_de", "so_lan_lap"] and named_rows[1][0] == "TCK-1001"
    error, missing = call("sheets_export", {"spreadsheet_id": "fake-sheet-ticket-tuan", "sheet": "Không có"})
    assert error and missing["error"]["code"] == "invalid_argument"
    error, not_sheet = call("sheets_export", {"spreadsheet_id": "fake-doc-quy-trinh-may-in", "sheet": ""})
    assert error and not_sheet["error"]["code"] == "unsupported_file_type"


def test_sheets_export_has_its_own_size_cap(google_fake_server, monkeypatch):
    monkeypatch.setattr(server, "MAX_EXPORT_BYTES", 50)
    error, body = call("sheets_export", {"spreadsheet_id": "fake-sheet-lon", "sheet": ""})
    assert error and body["error"]["code"] == "export_too_large"


def test_arguments_outside_schema_are_rejected_by_server(google_fake_server):
    result = call_tool(target(), SETTINGS, "drive_search", {"query": "x", "max_results": 1000})
    assert result.is_error


# --- Backend Google thật, HTTP giả (không gọi mạng) ---


def _key():
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
    key = {"type": "service_account", "client_email": "agent-reader@example-project.iam.gserviceaccount.com",
           "private_key_id": "kid-1", "private_key": pem, "token_uri": "https://oauth2.googleapis.com/token"}
    return key, private.public_key()


class _Response(BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeHttp:
    """Opener giả: ghi request, trả JSON theo URL."""

    def __init__(self, routes):
        self.routes = routes
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        for prefix, reply in self.routes:
            if request.full_url.startswith(prefix):
                if isinstance(reply, int):
                    raise urllib.error.HTTPError(request.full_url, reply, "err", {}, None)
                return _Response(json.dumps(reply).encode() if not isinstance(reply, bytes) else reply)
        raise AssertionError(f"URL không mong đợi: {request.full_url}")


def test_service_account_token_uses_drive_and_sheets_scopes_and_is_cached():
    key, public = _key()
    http = FakeHttp([("https://oauth2.googleapis.com/token", {"access_token": "tok-1", "expires_in": 3600})])
    token = backend_module.ServiceAccountToken(key, opener=http, clock=lambda: 1_800_000_000)
    assert token.get() == "tok-1" and token.get() == "tok-1"
    assert len(http.requests) == 1  # cache tới gần hạn
    body = dict(pair.split("=", 1) for pair in http.requests[0].data.decode().split("&"))
    assert body["grant_type"] == "urn%3Aietf%3Aparams%3Aoauth%3Agrant-type%3Ajwt-bearer"
    claims = jwt.decode(body["assertion"], public, algorithms=["RS256"], audience=key["token_uri"],
                        options={"verify_exp": False, "verify_iat": False})
    # Spec 023: service account chỉ thấy file được chia sẻ cho nó, nên `drive` bị giới hạn bởi việc chia sẻ (ghi khi
    # được chia sẻ quyền Editor, kể cả tạo file trong thư mục chia sẻ).
    assert claims["scope"].split() == ["https://www.googleapis.com/auth/drive",
                                       "https://www.googleapis.com/auth/spreadsheets"]
    assert claims["iss"] == key["client_email"]
    with pytest.raises(backend_module.BackendError):
        backend_module.ServiceAccountToken({"type": "authorized_user"})


def test_google_backend_builds_read_only_requests_and_maps_errors():
    key, _ = _key()
    http = FakeHttp([
        ("https://oauth2.googleapis.com/token", {"access_token": "tok-1", "expires_in": 3600}),
        ("https://www.googleapis.com/drive/v3/files?", {"files": [
            {"id": "f1", "name": "Quy trình", "mimeType": backend_module.DOC_MIME, "modifiedTime": "2026-09-01T00:00:00Z",
             "webViewLink": "https://docs.example.invalid/f1"}]}),
        ("https://www.googleapis.com/drive/v3/files/f1/export", b"Noi dung tai lieu"),
        ("https://www.googleapis.com/drive/v3/files/missing", 404),
    ])
    token = backend_module.ServiceAccountToken(key, opener=http, clock=lambda: 1_800_000_000)
    api = backend_module.GoogleApiBackend(token, opener=http)
    (found,) = api.search("it's", 5)
    assert found == {"file_id": "f1", "name": "Quy trình", "mime_type": backend_module.DOC_MIME,
                     "modified_time": "2026-09-01T00:00:00Z", "link": "https://docs.example.invalid/f1"}
    search = next(r for r in http.requests if r.full_url.startswith("https://www.googleapis.com/drive/v3/files?"))
    assert "it%5C%27s" in search.full_url and "trashed+%3D+false" in search.full_url  # escape nháy đơn
    assert search.get_header("Authorization") == "Bearer tok-1" and search.get_method() == "GET"
    assert api.document_text("f1") == "Noi dung tai lieu"
    with pytest.raises(backend_module.BackendError) as missing:
        api.metadata("missing")
    assert missing.value.code == "not_found" and "tok-1" not in missing.value.message
    assert all(r.get_method() in {"GET", "POST"} for r in http.requests)
    assert all(r.get_method() == "GET" for r in http.requests if "googleapis.com/drive" in r.full_url)


def test_backend_from_env_requires_key_or_fake(monkeypatch, tmp_path):
    monkeypatch.delenv(server.KEY_FILE_ENV, raising=False)
    monkeypatch.delenv(server.FAKE_ENV, raising=False)
    monkeypatch.delenv(server.AUTH_ENV, raising=False)
    with pytest.raises(SystemExit, match=server.KEY_FILE_ENV):
        server.backend_from_env()
    assert isinstance(server.backend_from_env(fake=True), backend_module.FakeBackend)
    monkeypatch.setenv(server.FAKE_ENV, "1")
    assert isinstance(server.backend_from_env(), backend_module.FakeBackend)
    monkeypatch.delenv(server.FAKE_ENV)
    bad = tmp_path / "key.json"
    bad.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit, match="service account"):
        server.backend_from_env(key_file=str(bad))
