"""Phía nền tảng của chuẩn connector (Spec 130 §9): client quản trị v2 (nhiều tài khoản, sức khỏe, tài sản, xóa dữ
liệu org) trên server dựng bằng `tools/connector_kit` (connector đồ chơi "Sổ ghi chú"), tương thích ngược với server
cũ (giao thức Spec 018/032; server Google lên kit ở Spec 131), cờ `internal` của danh mục và độ chịu drift của schema.
"""

import json
import uuid

import httpx2
import pytest

from integrations.mcp_account import (
    CONNECTOR_HEADER, ConnectedAccount, account_status, forget_org, list_accounts, list_assets, set_default_account,
    start_link, unlink, worst_health,
)
from integrations.mcp_client import McpCallError, check_egress, resolve_server
from integrations.mcp_directory import load_directory, parse_directory
from template.connectors import McpParams
from template.discovery import schema_compatible
from template.model import ToolManifest
from domain.canonical import content_digest
from tests.connector_support import admin_headers, connect, mcp_call, redirect_query
from tests.mcp_support import GOOGLE_TOKEN_ENV, link_fake_account, use_directory
from tests.notes_connector import ORG, OTHER_ORG, NotesApi, build

TOKEN_ENV = "CAI_NOTES_MCP_TOKEN"


class Recording(httpx2.HTTPTransport):
    """Transport thật, ghi lại header của mỗi request quản trị."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: list[tuple[str, dict[str, str]]] = []

    def handle_request(self, request):
        self.seen.append((request.url.path, dict(request.headers)))
        return super().handle_request(request)


@pytest.fixture
def notes(monkeypatch, tmp_path):
    api = NotesApi()
    running, manager, _ = build(api)
    monkeypatch.setenv(TOKEN_ENV, running.token)
    use_directory(monkeypatch, tmp_path, {"notes": running.url, "notes-personal": running.url},
                  notes={"auth_ref": f"env:{TOKEN_ENV}", "org_oauth": True, "allow_write": True},
                  **{"notes-personal": {"auth_ref": f"env:{TOKEN_ENV}", "user_oauth": True}})
    yield running, manager, api, load_directory()
    running.stop()


def test_v2_accounts_default_reconnect_unlink_one_and_assets(notes):
    running, _, _, directory = notes
    entry = directory.get("notes")
    assert list_accounts(entry, ORG) == []
    redirect_query(connect(running, ORG, "notes"))
    redirect_query(connect(running, ORG, "notes", identity="marketing@"))
    recording = Recording()
    first, second = list_accounts(entry, ORG, transport=recording)
    assert (first.label, first.default, first.health, first.status) == ("chu-shop@example.test", True, "ok", "connected")
    assert (second.label, second.default) == ("marketing@example.test", False)
    assert first.write_access is True and "notes.write" in first.scopes and first.connected_at is not None
    assert not first.legacy and len(first.account_id) == 16
    # Header connector đi cùng mọi request quản trị (server nhiều product chọn đúng product).
    assert recording.seen[0][0] == "/admin/accounts" and recording.seen[0][1][CONNECTOR_HEADER.lower()] == "notes"
    assert worst_health([first, second]) == "ok" and worst_health([]) is None

    set_default_account(entry, ORG, second.account_id)
    assert [account.default for account in list_accounts(entry, ORG)] == [False, True]
    with pytest.raises(McpCallError) as raised:
        set_default_account(entry, ORG, "0" * 16)
    assert raised.value.code == "not_found"
    with pytest.raises(McpCallError) as raised:
        set_default_account(entry, ORG, "not-an-id")
    assert raised.value.code == "invalid_argument"

    # Tài sản: mặc định là tài khoản mặc định; lọc theo tài khoản và loại.
    assert list_assets(entry, ORG) == (second.account_id, [])
    found, assets = list_assets(entry, ORG, account_id=first.account_id, kind="notebook")
    assert found == first.account_id
    assert assets == [{"id": "nb-1", "name": "Cửa hàng chính", "kind": "notebook", "currency": "VND"}]
    with pytest.raises(McpCallError) as raised:
        list_assets(entry, ORG, kind="Bad Kind")
    assert raised.value.code == "invalid_argument"
    with pytest.raises(McpCallError) as raised:
        list_assets(entry, OTHER_ORG)
    assert raised.value.code == "not_connected"

    # Kết nối lại đúng tài khoản: URL cùng origin của server; tài khoản lạ → not_found.
    url = start_link(entry, ORG, return_hint="notes", account_id=first.account_id)
    assert url.startswith(running.origin)
    with pytest.raises(McpCallError) as raised:
        start_link(entry, ORG, return_hint="notes", account_id="f" * 16)
    assert raised.value.code == "not_found"

    # Ngắt một tài khoản: tài khoản còn lại thành mặc định.
    result = unlink(entry, ORG, account_id=second.account_id)
    assert (result.applicable, result.revoked, result.removed) == (True, True, 1)
    remaining = list_accounts(entry, ORG)
    assert [(account.label, account.default) for account in remaining] == [("chu-shop@example.test", True)]
    # Giao thức cũ vẫn trả tài khoản mặc định (trang Kết nối cũ, chain sau đăng nhập).
    status = account_status(entry, ORG)
    assert (status.status, status.email) == ("connected", "chu-shop@example.test")


def test_v2_health_reports_reauth(notes):
    running, manager, api, directory = notes
    entry = directory.get("notes")
    redirect_query(connect(running, ORG, "notes"))
    # Người dùng thu hồi quyền ở nhà cung cấp: lần làm mới token kế tiếp ghi nhận cần kết nối lại.
    manager._access.clear()  # noqa: SLF001 — buộc làm mới ở lời gọi sau
    api.expire("u1")
    is_error, body = mcp_call(running, ORG, "notes_list", {})
    assert is_error and body["error"]["code"] == "account_reauth_required"
    (account,) = list_accounts(entry, ORG)
    assert (account.status, account.health, account.action) == ("reauth_required", "reauth_required", "reconnect")
    assert worst_health([account, ConnectedAccount(account_id=None, label=None, default=False, status="connected",
                                                   health="expiring")]) == "reauth_required"


def test_v2_personal_accounts_and_forget_org(notes):
    running, _, _, directory = notes
    org, personal = directory.get("notes"), directory.get("notes-personal")
    redirect_query(connect(running, ORG, "notes"))
    redirect_query(connect(running, ORG, "notes", subject="user-a"))
    redirect_query(connect(running, OTHER_ORG, "notes"))
    (mine,) = list_accounts(personal, ORG, subject="user-a")
    assert mine.label == "chu-shop@example.test" and mine.default
    assert list_accounts(personal, ORG, subject="user-b") == []

    (result,) = forget_org(ORG, directory)
    assert set(result.connector_ids) == {"notes", "notes-personal"} and result.origin == running.origin
    assert (result.removed, result.revoked, result.error_code) == (2, 2, None)
    assert list_accounts(org, ORG) == [] and list_accounts(personal, ORG, subject="user-a") == []
    assert len(list_accounts(org, OTHER_ORG)) == 1  # org khác không bị đụng


def test_forget_org_reports_unreachable_server(notes, monkeypatch):
    running, _, _, directory = notes
    running.stop()
    (result,) = forget_org(ORG, directory)
    assert result.error_code == "unavailable" and result.removed == 0


class LegacyServer:
    """Server cũ (giao thức Spec 018/032, chưa theo Spec 130) trong bộ nhớ: không có `/admin/accounts` và
    `/admin/oauth/forget-org` (404 không có mã), một tài khoản mỗi (org, người)."""

    def __init__(self) -> None:
        self.accounts: dict[tuple[str, str | None], str] = {}

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        org = request.headers.get("x-cai-org-id")
        body = json.loads(request.content or b"{}") if request.method == "POST" else {}
        subject = request.url.params.get("subject") or body.get("subject")
        path = request.url.path
        if path == "/admin/oauth/status":
            email = self.accounts.get((org, subject))
            return httpx2.Response(200, json={"mode": "fake", "status": "connected" if email else "not_connected",
                                              "email": email, "write_access": bool(email)})
        if path == "/admin/oauth/subjects":
            return httpx2.Response(200, json={"mode": "fake", "subjects": [
                {"subject": who, "status": "connected", "email": email, "write_access": True}
                for (owner, who), email in sorted(self.accounts.items(), key=str) if owner == org and who]})
        if path == "/admin/oauth/disconnect":
            had = self.accounts.pop((org, subject), None) is not None
            return httpx2.Response(200, json={"mode": "fake", "status": "not_connected", "email": None,
                                              "had_account": had, "revoked": had})
        return httpx2.Response(404, text="Not Found")


def test_legacy_server_lists_one_account_and_forgets_by_old_protocol(monkeypatch, tmp_path):
    """Server cũ: danh sách tài khoản dựng từ trạng thái giao thức cũ; xóa dữ liệu org ngắt từng tài khoản."""
    org = f"org-legacy-{uuid.uuid4().hex[:8]}"
    monkeypatch.setenv(GOOGLE_TOKEN_ENV, "legacy-token")
    use_directory(monkeypatch, tmp_path, {"google-workspace": "http://127.0.0.1:8799/mcp",
                                          "google-personal": "http://127.0.0.1:8799/mcp"},
                  **{"google-personal": {"auth_ref": f"env:{GOOGLE_TOKEN_ENV}", "user_oauth": True}})
    directory = load_directory()
    entry = directory.get("google-workspace")
    legacy = LegacyServer()
    transport = httpx2.MockTransport(legacy)
    assert list_accounts(entry, org, transport=transport) == []
    legacy.accounts[(org, None)] = "admin@example.test"
    legacy.accounts[(org, "user-legacy")] = "user@example.test"
    (account,) = list_accounts(entry, org, transport=transport)
    assert account.legacy and account.account_id is None and account.default and account.health == "ok"
    assert account.label == "admin@example.test"
    (personal,) = list_accounts(directory.get("google-personal"), org, subject="user-legacy", transport=transport)
    assert personal.legacy

    (result,) = forget_org(org, directory, transport=transport)
    assert (result.removed, result.revoked, result.error_code) == (2, 2, None)
    assert legacy.accounts == {}


def test_google_server_speaks_v2_accounts_and_forget_org(google_fake_server, monkeypatch, tmp_path):
    """Spec 131: server Google dựng trên connector kit (không còn đường tương thích cũ)."""
    org = f"org-google-v2-{uuid.uuid4().hex[:8]}"
    use_directory(monkeypatch, tmp_path, {"google-workspace": google_fake_server.url,
                                          "google-personal": google_fake_server.url},
                  **{"google-personal": {"auth_ref": f"env:{GOOGLE_TOKEN_ENV}", "user_oauth": True}})
    directory = load_directory()
    entry = directory.get("google-workspace")
    assert list_accounts(entry, org) == []
    link_fake_account(google_fake_server, org)
    link_fake_account(google_fake_server, org, subject="user-v2", hint="google-personal")
    (account,) = list_accounts(entry, org)
    assert not account.legacy and account.account_id and account.default and account.health == "ok"
    assert account.label and "@" in account.label and account.write_access is True
    (personal,) = list_accounts(directory.get("google-personal"), org, subject="user-v2")
    assert not personal.legacy
    (result,) = forget_org(org, directory)
    assert (result.removed, result.error_code) == (2, None)
    assert list_accounts(entry, org) == []
    assert list_accounts(directory.get("google-personal"), org, subject="user-v2") == []


def test_admin_protocol_without_bearer_is_refused(notes):
    running, _, _, _ = notes
    response = httpx2.get(f"{running.origin}/admin/accounts", headers={"X-Cai-Org-Id": ORG})
    assert response.status_code == 401
    ok = httpx2.get(f"{running.origin}/admin/accounts", headers=admin_headers(running, ORG, "notes"))
    assert ok.status_code == 200 and ok.json()["multi_account"] is True


# --- Cờ `internal` của danh mục (Spec 130 §9.7) ---


def test_internal_entry_allows_private_http_only_for_itself(monkeypatch, tmp_path):
    use_directory(monkeypatch, tmp_path, {"meta": "http://mcp-meta.cai.internal:8770/mcp",
                                          "outside": "http://outside.example.test:8080/mcp",
                                          "public": "https://mcp.example.test/mcp"},
                  meta={"internal": True})
    directory = load_directory()
    assert directory.internal_origins() == {"http://mcp-meta.cai.internal:8770"}

    def params(connector: str) -> McpParams:
        return McpParams(server_ref=f"directory:{connector}", remote_tool="x")

    internal = resolve_server(params("meta"), environment="production")
    # Địa chỉ riêng của mạng deployment được phép với mục internal, không với mục khác.
    check_egress(internal, environment="production", resolver=lambda host, port: ["10.0.3.7"])
    with pytest.raises(McpCallError) as raised:
        resolve_server(params("outside"), environment="production")
    assert raised.value.code == "not_allowed"
    public = resolve_server(params("public"), environment="production")
    with pytest.raises(McpCallError) as raised:
        check_egress(public, environment="production", resolver=lambda host, port: ["10.0.3.7"])
    assert raised.value.code == "egress_blocked"


def test_internal_origin_shared_with_public_entry_is_not_internal():
    directory = parse_directory("""
connectors:
  - {connector_id: a, name: A, description: a, url: 'http://mcp.cai.internal:8770/mcp', internal: true}
  - {connector_id: b, name: B, description: b, url: 'http://mcp.cai.internal:8770/mcp'}
""")
    assert directory.internal_origins() == frozenset()


# --- Schema thêm thuộc tính tùy chọn không phải drift (Spec 130 §9.5) ---


def _manifest(schema: dict) -> ToolManifest:
    return ToolManifest(tool_id="notes_list", connector="mcp", server_origin="http://127.0.0.1:1",
                        remote_tool="notes_list", input_schema=schema, input_schema_digest=content_digest(schema))


BASE = {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"],
        "additionalProperties": False}


@pytest.mark.parametrize(("live", "compatible"), [
    (BASE, True),
    ({**BASE, "properties": {**BASE["properties"], "account": {"type": "string", "default": ""}}}, True),
    ({**BASE, "properties": {**BASE["properties"], "account": {"type": "string"}}, "required": ["query", "account"]},
     False),
    ({**BASE, "properties": {"query": {"type": "integer"}}}, False),
    ({**BASE, "properties": {}}, False),
    ({**BASE, "additionalProperties": True}, False),
    ("not a schema", False),
])
def test_schema_compatible_allows_only_new_optional_properties(live, compatible):
    assert schema_compatible(_manifest(BASE), live) is compatible
