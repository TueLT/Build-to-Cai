"""MCP server Google trên connector kit (Spec 131, Spec 130, ADR 025; giữ hành vi Spec 018/032/057): bearer, luồng
OAuth giả, state niêm phong một lần, cách ly org, nhiều tài khoản, `invalid_grant`, thu hồi, hồ sơ scope, nhập kho token
cũ, và client quản trị phía cAI (`integrations.mcp_account`).

Không gọi Google: server chạy chế độ fake trong thread (Google giả `GoogleOAuthSim` sau adapter OAuth thật); adapter
`GoogleOAuthProvider` thật còn chạy với transport giả để kiểm URL đồng ý, scope, danh tính và thu hồi.
"""

import base64
import json
import urllib.parse

import httpx2
import pytest
from cryptography.fernet import Fernet

from integrations import mcp_account
from integrations.mcp_client import McpCallError, McpSettings, call_tool, remote_error_code, resolve_server, result_text
from integrations.mcp_directory import load_directory
from template.connectors import McpParams
from tests.mcp_support import GOOGLE_TOKEN_ENV, link_fake_account, load_google_server, use_directory

server = load_google_server()
google_accounts = server.sys.modules["google_accounts"]
kit_accounts = server.sys.modules["connector_kit.accounts"]
kit_http = server.sys.modules["connector_kit.http"]
kit_vault = server.sys.modules["connector_kit.vault"]
kit_errors = server.sys.modules["connector_kit.errors"]
SETTINGS = McpSettings(timeout_seconds=10, max_response_bytes=1_000_000, max_output_chars=8000)
ORG_A, ORG_B = "org-oauth-a", "org-oauth-b"
RETURN_URL = "http://127.0.0.1:5999/connections"
DEMO = google_accounts.FAKE_ACCOUNT_EMAIL
OTHER = google_accounts.FAKE_OTHER_EMAIL


@pytest.fixture
def google(monkeypatch, tmp_path):
    """Server fake riêng cho từng test (kho token sạch) + danh mục trỏ tới nó."""
    running = server.start_in_thread(return_url=RETURN_URL)
    use_directory(monkeypatch, tmp_path, {"google-workspace": running.url})
    yield running
    running.stop()


def auth(running, org=None, token=None):
    headers = {"Authorization": f"Bearer {token or running.token}"}
    return headers | ({"X-Cai-Org-Id": org} if org else {})


def call(org, tool="drive_search", args=None):
    params = McpParams(server_ref="directory:google-workspace", remote_tool=tool, risk_tier="RX",
                       auth_ref=f"env:{GOOGLE_TOKEN_ENV}")
    result = call_tool(resolve_server(params, environment="test", org_id=org), SETTINGS, tool,
                       args or {"query": "máy in", "max_results": 3})
    text, _ = result_text(result)
    return result, json.loads(text)


def start(running, org, hint="google-workspace", **extra):
    response = httpx2.post(f"{running.origin}/admin/oauth/start", json={"return_hint": hint} | extra,
                           headers=auth(running, org))
    assert response.status_code == 200, response.text
    url = response.json()["authorization_url"]
    return url, urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["state"][0]


def consent_links(url):
    """Màn đồng ý giả: [(chữ của link, URL tuyệt đối)] theo thứ tự trên trang."""
    page = httpx2.get(url)
    assert page.status_code == 200, page.text
    links = []
    for part in page.text.split('<a href="')[1:]:
        href, _, rest = part.partition('">')
        links.append((rest.split("</a>")[0], urllib.parse.urljoin(url, href.replace("&amp;", "&"))))
    return page.text, links


def status_of(running, org, subject=None):
    params = {"subject": subject} if subject else None
    return httpx2.get(f"{running.origin}/admin/oauth/status", params=params, headers=auth(running, org)).json()


def account_id(email):
    return kit_accounts.account_id_for("google", email)


# --- Bearer token chia sẻ ---


def test_every_request_needs_the_shared_bearer_except_browser_paths(google):
    mcp_body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    for headers in ({}, {"Authorization": "Bearer sai"}, {"Authorization": google.token}):
        assert httpx2.post(google.url, json=mcp_body, headers=headers).status_code == 401
        for path in ("/admin/oauth/status", "/admin/accounts", "/admin/oauth/subjects"):
            assert httpx2.get(f"{google.origin}{path}", headers=headers | {"X-Cai-Org-Id": ORG_A}).status_code == 401
        for path in ("/admin/oauth/start", "/admin/oauth/disconnect", "/admin/accounts/default",
                     "/admin/oauth/forget-org", "/admin/calendar/freebusy"):
            assert httpx2.post(f"{google.origin}{path}", json={}, headers=headers).status_code == 401
    assert status_of(google, ORG_A) == {"mode": "fake", "status": "not_connected", "email": None, "label": None,
                                        "write_access": False, "accounts": 0}
    # Header org sai dạng → 400; callback và healthz không cần bearer, nhưng callback cần state hợp lệ.
    assert httpx2.get(f"{google.origin}/admin/oauth/status", headers=auth(google, "ORG/../x")).status_code == 400
    for path in ("/oauth/callback", "/oauth/google/callback"):
        assert httpx2.get(f"{google.origin}{path}", params={"state": "khong-co", "code": "x"}).status_code == 400
    assert httpx2.get(f"{google.origin}/healthz").json() == {"status": "ok"}
    # Client của cAI thiếu bearer: danh mục khai auth_ref nhưng env trống → không gọi được.
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv(GOOGLE_TOKEN_ENV, "")
        with pytest.raises(McpCallError) as missing:
            call(ORG_A)
    assert missing.value.code == "credential_missing"


# --- Luồng OAuth giả + state ---


def test_fake_oauth_flow_connects_org_and_redirects_back(google):
    url, state = start(google, ORG_A)
    assert url.startswith(f"{google.origin}/oauth/fake-consent?")
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert (query["access_type"], query["prompt"], query["code_challenge_method"]) == ("offline", "consent", "S256")
    text, links = consent_links(url)
    assert "Chế độ fake" in text and "drive.readonly" in text  # hồ sơ mặc định `full`
    assert [label for label, _ in links] == [f"Cho phép bằng {DEMO}", "chỉ quyền đọc", f"Cho phép bằng {OTHER}",
                                             "chỉ quyền đọc", "Từ chối"]
    allow = links[0][1]
    back = httpx2.get(allow)
    assert back.status_code == 303
    assert back.headers["location"] == (f"{RETURN_URL}?connector=google-workspace&oauth=connected"
                                        f"&account={account_id(DEMO)}")
    assert status_of(google, ORG_A) == {"mode": "fake", "status": "connected", "email": DEMO, "label": DEMO,
                                        "write_access": True, "accounts": 1, "health": "ok"}
    # State dùng một lần: gọi lại callback bị từ chối, không đổi trạng thái; màn đồng ý cũng không mở lại được.
    assert httpx2.get(allow).status_code == 400
    assert httpx2.get(f"{google.origin}/oauth/fake-consent", params={"state": state}).status_code == 400
    error, body = call(ORG_A)
    assert not error.is_error and body["files"][0]["file_id"] == "fake-doc-quy-trinh-may-in"


def test_callback_rejects_bad_state_reports_denial_and_bad_code(google):
    assert httpx2.get(f"{google.origin}/oauth/callback", params={"code": "simcode-1"}).status_code == 400
    _, state = start(google, ORG_A)
    denied = httpx2.get(f"{google.origin}/oauth/callback", params={"state": state, "error": "access_denied"})
    assert denied.status_code == 303 and denied.headers["location"].endswith("oauth=denied")
    assert httpx2.get(f"{google.origin}/oauth/callback", params={"state": state, "code": "x"}).status_code == 400
    _, state = start(google, ORG_A)
    bad_code = httpx2.get(f"{google.origin}/oauth/callback", params={"state": state, "code": "khong-phai-code"})
    assert bad_code.headers["location"].endswith("oauth=error&reason=token_exchange_failed")
    # State niêm phong của chỗ khác (khóa khác) hoặc bị sửa → không hợp lệ.
    other = kit_accounts.StateSealer().seal(kit_accounts.PendingLogin("google", ORG_A, None, "v" * 43, None, None,
                                                                      None, None))
    assert httpx2.get(f"{google.origin}/oauth/callback", params={"state": other, "code": "x"}).status_code == 400
    for field in ({"return_hint": "../evil"}, {"return_hint": "https://evil.example"}):
        assert httpx2.post(f"{google.origin}/admin/oauth/start", json=field,
                           headers=auth(google, ORG_A)).status_code == 400
    assert status_of(google, ORG_A)["status"] == "not_connected"


def test_read_only_consent_connects_without_write_access(google):
    url, _ = start(google, ORG_A)
    _, links = consent_links(url)
    assert httpx2.get(links[1][1]).headers["location"].endswith(f"oauth=connected&account={account_id(DEMO)}")
    status = status_of(google, ORG_A)
    assert (status["status"], status["write_access"], status["health"]) == ("connected", False, "ok")
    accounts = httpx2.get(f"{google.origin}/admin/accounts", headers=auth(google, ORG_A)).json()["accounts"]
    assert accounts[0]["health"]["action"] == "grant_write"
    assert not call(ORG_A)[0].is_error


# --- Cách ly org, chưa kết nối ---


def test_each_org_has_its_own_token(google):
    assert link_fake_account(google, ORG_A).status_code == 303
    result, body = call(ORG_B)
    assert result.is_error and body["error"]["code"] == "account_not_connected"
    assert remote_error_code(result) == "account_not_connected"
    result, _ = call(None)  # không có header org → không dùng token của org nào
    assert result.is_error and remote_error_code(result) == "account_not_connected"
    assert not call(ORG_A)[0].is_error
    manager = google.manager
    ((_, record_a),) = manager.records(ORG_A)
    assert link_fake_account(google, ORG_B).status_code == 303
    ((_, record_b),) = manager.records(ORG_B)
    assert record_b["credentials"]["refresh_token"] != record_a["credentials"]["refresh_token"]
    # Ngắt org B không đụng org A.
    assert httpx2.post(f"{google.origin}/admin/oauth/disconnect", headers=auth(google, ORG_B)).status_code == 200
    assert not call(ORG_A)[0].is_error
    assert call(ORG_B)[1]["error"]["code"] == "account_not_connected"


# --- Nhiều tài khoản (Spec 130 §1) ---


def test_two_accounts_per_org_default_and_account_argument(google):
    assert link_fake_account(google, ORG_A).status_code == 303
    assert link_fake_account(google, ORG_A, email=OTHER, write=False).status_code == 303
    listed = httpx2.get(f"{google.origin}/admin/accounts", headers=auth(google, ORG_A)).json()
    assert (listed["product"], listed["multi_account"]) == ("google", True)
    assert [(item["label"], item["default"], item["write_access"]) for item in listed["accounts"]] == [
        (DEMO, True, True), (OTHER, False, False)]
    # `account` chọn tài khoản theo nhãn hoặc id; tài khoản thứ hai chưa có quyền ghi.
    assert not call(ORG_A, args={"query": "máy in", "max_results": 3, "account": OTHER})[0].is_error
    error, body = call(ORG_A, "sheets_append_rows", {
        "spreadsheet_id": "fake-sheet-nhat-ky-xu-ly", "range": "Nhật ký!A:C", "values": '[["a"]]',
        "account": account_id(OTHER)})
    assert error.is_error and body["error"]["code"] == "insufficient_scope"
    error, body = call(ORG_A, args={"query": "x", "max_results": 3, "account": "khong-co@example.test"})
    assert error.is_error and body["error"]["code"] == "account_not_found"
    assert {item["label"] for item in body["error"]["details"]["accounts"]} == {DEMO, OTHER}
    # Spec 130 §3: model xem danh sách tài khoản (nhãn, mặc định, sức khỏe, quyền ghi) bằng tool riêng.
    error, body = call(ORG_A, "google_list_accounts", {})
    assert not error.is_error
    assert [(item["label"], item["default"], item["health"], item["write_access"]) for item in body["accounts"]] == [
        (DEMO, True, "ok", True), (OTHER, False, "ok", False)]
    # Đổi mặc định → trạng thái giao thức cũ theo tài khoản mặc định; ngắt riêng một tài khoản.
    changed = httpx2.post(f"{google.origin}/admin/accounts/default", json={"account_id": account_id(OTHER)},
                          headers=auth(google, ORG_A))
    assert changed.json() == {"default": account_id(OTHER)}
    assert (status_of(google, ORG_A)["email"], status_of(google, ORG_A)["accounts"]) == (OTHER, 2)
    gone = httpx2.post(f"{google.origin}/admin/oauth/disconnect", json={"account_id": account_id(OTHER)},
                       headers=auth(google, ORG_A)).json()
    assert (gone["removed"], gone["revoked"]) == (1, True)
    assert (status_of(google, ORG_A)["email"], status_of(google, ORG_A)["accounts"]) == (DEMO, 1)


# --- invalid_grant và ngắt kết nối ---


def test_invalid_grant_marks_reauth_and_asks_to_reconnect(google):
    assert link_fake_account(google, ORG_A).status_code == 303
    google.workspace.revoke_all()
    result, body = call(ORG_A)
    assert result.is_error and body["error"]["code"] == "account_reauth_required"
    ((_, record),) = google.manager.records(ORG_A)
    assert record["status"] == "reauth_required" and record["credentials"] == {}
    status = status_of(google, ORG_A)
    assert (status["status"], status["email"], status["write_access"], status["health"]) == (
        "reauth_required", DEMO, False, "reauth_required")
    google.workspace.restore_all()
    assert call(ORG_A)[1]["error"]["code"] == "account_reauth_required"  # không tự kết nối lại
    # Kết nối lại đúng tài khoản: start với account_id → login_hint là email của tài khoản.
    url, _ = start(google, ORG_A, account_id=account_id(DEMO))
    assert dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["login_hint"] == DEMO
    _, links = consent_links(url + "&login_hint=" + urllib.parse.quote(DEMO))
    assert links[0][0] == f"Cho phép bằng {DEMO}"
    assert httpx2.get(links[0][1]).status_code == 303
    assert not call(ORG_A)[0].is_error and status_of(google, ORG_A)["status"] == "connected"


def test_reconnect_for_one_account_rejects_another_identity(google):
    assert link_fake_account(google, ORG_A).status_code == 303
    url, _ = start(google, ORG_A, account_id=account_id(DEMO))
    _, links = consent_links(url)
    other = next(href for label, href in links if label == f"Cho phép bằng {OTHER}")
    assert httpx2.get(other).headers["location"].endswith("oauth=error&reason=account_mismatch")
    assert google.manager.provider.client.transport.revoked_tokens  # token của tài khoản sai bị thu hồi
    assert [record["label"] for _, record in google.manager.records(ORG_A)] == [DEMO]


def test_disconnect_revokes_and_deletes_token(google):
    assert link_fake_account(google, ORG_A).status_code == 303
    ((_, record),) = google.manager.records(ORG_A)
    refresh = record["credentials"]["refresh_token"]
    response = httpx2.post(f"{google.origin}/admin/oauth/disconnect", headers=auth(google, ORG_A))
    assert response.status_code == 200
    assert response.json() == {"mode": "fake", "status": "not_connected", "email": None, "had_account": True,
                               "removed": 1, "revoked": True, "revoked_count": 1}
    assert google.workspace.sim.revoked_tokens == [refresh]
    assert google.manager.records(ORG_A) == []
    assert call(ORG_A)[1]["error"]["code"] == "account_not_connected"


def test_forget_org_removes_org_and_personal_accounts(google):
    assert link_fake_account(google, ORG_A).status_code == 303
    assert link_fake_account(google, ORG_A, subject="user-a", hint="google-personal").status_code == 303
    assert link_fake_account(google, ORG_B).status_code == 303
    forgot = httpx2.post(f"{google.origin}/admin/oauth/forget-org", headers=auth(google, ORG_A))
    assert forgot.json() == {"removed": 2, "revoked": 2}
    assert status_of(google, ORG_A)["status"] == "not_connected"
    assert status_of(google, ORG_A, "user-a")["status"] == "not_connected"
    assert status_of(google, ORG_B)["status"] == "connected"


# --- Client quản trị phía cAI (integrations.mcp_account) ---


def test_cai_account_client_uses_bearer_org_header_and_validates_urls(google):
    entry = load_directory().get("google-workspace")
    assert entry.org_oauth and entry.auth_ref == f"env:{GOOGLE_TOKEN_ENV}"
    assert mcp_account.account_status(entry, ORG_A, environment="test") == mcp_account.AccountStatus(
        "not_connected", write_access=False)
    url = mcp_account.start_link(entry, ORG_A, return_hint="google-workspace", environment="test")
    assert url.startswith(f"{google.origin}/oauth/fake-consent?")
    assert link_fake_account(google, ORG_A).status_code == 303
    assert mcp_account.account_status(entry, ORG_A, environment="test") == mcp_account.AccountStatus(
        "connected", DEMO, write_access=True)
    (account,) = mcp_account.list_accounts(entry, ORG_A, environment="test")
    assert (account.account_id, account.label, account.default, account.health, account.legacy) == (
        account_id(DEMO), DEMO, True, "ok", False)
    assert mcp_account.account_status(entry, ORG_B, environment="test").status == "not_connected"
    assert mcp_account.unlink(entry, ORG_A, environment="test") == mcp_account.UnlinkResult(True, True, True, 1)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv(GOOGLE_TOKEN_ENV, "sai-token")
        wrong = mcp_account.account_status(entry, ORG_A, environment="test")
    assert wrong == mcp_account.AccountStatus("unavailable", error_code="credential_missing")

    def reply(payload):
        return httpx2.MockTransport(lambda request: httpx2.Response(200, json=payload))

    for evil in ("http://evil.example/login", "javascript:alert(1)", "https://user:pw@accounts.example/x"):
        with pytest.raises(McpCallError) as bad:
            mcp_account.start_link(entry, ORG_A, return_hint="google-workspace", environment="test",
                                   transport=reply({"authorization_url": evil}))
        assert bad.value.code == "protocol_error"
    good = mcp_account.start_link(entry, ORG_A, return_hint="google-workspace", environment="test",
                                  transport=reply({"authorization_url": "https://accounts.google.com/o/oauth2/v2/auth?x=1"}))
    assert good.startswith("https://accounts.google.com/")
    odd = mcp_account.account_status(entry, ORG_A, environment="test", transport=reply({"status": "hacked"}))
    assert odd.status == "unavailable"


def test_service_account_mode_has_no_oauth_flow(monkeypatch, tmp_path):
    sa = server.ServiceAccountWorkspace(server.sys.modules["google_backend"].FakeBackend(), "reader@example.test")
    running = server.start_in_thread(sa)
    try:
        use_directory(monkeypatch, tmp_path, {"google-workspace": running.url})
        assert status_of(running, ORG_A) == {"mode": "service_account", "status": "connected",
                                             "email": "reader@example.test", "write_access": True}
        started = httpx2.post(f"{running.origin}/admin/oauth/start", json={}, headers=auth(running, ORG_A))
        assert started.status_code == 409 and started.json()["error"]["code"] == "oauth_not_enabled"
        assert httpx2.post(running.url, json={}, headers={}).status_code == 401
        entry = load_directory().get("google-workspace")
        assert mcp_account.unlink(entry, ORG_A, environment="test") == mcp_account.UnlinkResult(False)
        assert not call(ORG_A)[0].is_error  # service account: mọi org dùng chung, như Spec 016
    finally:
        running.stop()


# --- Adapter OAuth thật với transport giả (không gọi Google) ---


def _id_token(email):
    payload = base64.urlsafe_b64encode(json.dumps({"email": email, "aud": "client-1"}).encode()).rstrip(b"=").decode()
    return f"eyJhbGciOiJSUzI1NiJ9.{payload}.sig"


class FakeGoogle:
    """Token endpoint + revoke giả: `replies[url]` = payload (hoặc hàm của form) → JSON; tuple (status, payload)."""

    def __init__(self, replies):
        self.replies = replies
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        reply = self.replies[request.url]
        reply = reply(self.form(len(self.requests) - 1)) if callable(reply) else reply
        status, payload = reply if isinstance(reply, tuple) else (200, reply)
        return kit_http.HttpResponse(status, {}, json.dumps(payload).encode())

    def form(self, index):
        return dict(urllib.parse.parse_qsl(self.requests[index].body.decode()))

    def to(self, url):
        return [index for index, request in enumerate(self.requests) if request.url == url]


def manager_for(http, *, profile="full", clock=None):
    product = google_accounts.product_config(profile)
    extra = {"clock": clock} if clock else {}
    provider = google_accounts.GoogleOAuthProvider(
        google_accounts.oauth_config("client-1", "secret-1", "http://127.0.0.1:8766/oauth/google/callback"),
        google_accounts.provider_client(http), product, **extra)
    return kit_accounts.AccountManager(product, provider, kit_vault.MemoryVault(), kit_accounts.StateSealer(), **extra)


def pending_of(manager, url):
    state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["state"]
    return manager.sealer.consume(state)


READ = google_accounts.product_config("full").required_scopes
WRITE = google_accounts.product_config("full").write_scopes
TOKEN, REVOKE = google_accounts.TOKEN_URL, google_accounts.REVOKE_URL


def token_reply(email="agent@example.test", scopes=READ + WRITE, refresh="rt-1"):
    return {"access_token": "at-1", "refresh_token": refresh, "expires_in": 3599,
            "scope": " ".join(("openid", "https://www.googleapis.com/auth/userinfo.email", *scopes)),
            "id_token": _id_token(email)}


def test_authorization_url_uses_pkce_offline_access_and_profile_scopes():
    for profile, drive in (("full", "drive.readonly"), ("picked", "drive.file")):
        manager = manager_for(FakeGoogle({}), profile=profile)
        url = manager.start(ORG_A, None, return_hint="google-workspace")
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        assert url.startswith(google_accounts.AUTH_URL + "?")
        assert (query["response_type"], query["access_type"], query["prompt"], query["code_challenge_method"]) == (
            "code", "offline", "consent", "S256")
        # Đọc bắt buộc, rồi ghi (bỏ chọn được ở màn đồng ý), rồi danh tính.
        product = google_accounts.product_config(profile)
        assert query["scope"].split() == [*product.required_scopes, *product.write_scopes, "openid", "email"]
        assert f"https://www.googleapis.com/auth/{drive}" in query["scope"]
        assert ("drive.readonly" in query["scope"]) is (profile == "full")
        assert "secret-1" not in url and "login_hint" not in query
        pending = pending_of(manager, url)
        assert (pending.org_id, pending.subject, pending.return_hint) == (ORG_A, None, "google-workspace")


def test_exchange_stores_granted_scopes_identity_and_implied_read():
    http = FakeGoogle({TOKEN: token_reply(scopes=(google_accounts.DRIVE_READONLY, google_accounts.SHEETS,
                                                  google_accounts.CALENDAR_READONLY))})
    manager = manager_for(http)
    view = manager.complete(pending_of(manager, manager.start(ORG_A, None, return_hint=None)), "code-1")
    sent = http.form(0)
    assert (sent["grant_type"], sent["code"], sent["client_id"]) == ("authorization_code", "code-1", "client-1")
    assert len(sent["code_verifier"]) >= 43
    # `spreadsheets` thay được `spreadsheets.readonly`; không lưu `openid`/`email`; chưa có scope ghi lịch → chỉ đọc.
    assert view["scopes"] == sorted([google_accounts.CALENDAR_READONLY, google_accounts.DRIVE_READONLY,
                                     google_accounts.SHEETS, google_accounts.SHEETS_READONLY])
    assert (view["label"], view["account_id"], view["write_access"]) == ("agent@example.test",
                                                                        account_id("agent@example.test"), False)


def test_exchange_refuses_missing_scope_or_email_and_revokes():
    narrow = FakeGoogle({TOKEN: token_reply(scopes=(google_accounts.DRIVE_READONLY,)), REVOKE: {}})
    manager = manager_for(narrow)
    with pytest.raises(kit_errors.OAuthFlowError) as refused:
        manager.complete(pending_of(manager, manager.start(ORG_A, None, return_hint=None)), "code-1")
    assert refused.value.code == "insufficient_scope"
    assert narrow.form(narrow.to(REVOKE)[0])["token"] == "rt-1" and manager.records(ORG_A) == []
    nameless = FakeGoogle({TOKEN: token_reply() | {"id_token": ""}, REVOKE: {}})
    manager = manager_for(nameless)
    with pytest.raises(kit_errors.OAuthFlowError) as no_email:
        manager.complete(pending_of(manager, manager.start(ORG_A, None, return_hint=None)), "code-1")
    assert no_email.value.code == "no_email" and nameless.to(REVOKE)


def test_invalid_grant_on_refresh_and_revoke_on_disconnect_with_real_adapter():
    calls = {"refresh": 0}

    def token_endpoint(form):
        if form["grant_type"] == "refresh_token":
            calls["refresh"] += 1
            return (400, {"error": "invalid_grant"}) if calls["refresh"] > 1 else {"access_token": "at-2",
                                                                                   "expires_in": 3600}
        return token_reply(refresh="rt-secret")

    http = FakeGoogle({TOKEN: token_endpoint, REVOKE: {}})
    now = [1000.0]
    manager = manager_for(http, clock=lambda: now[0])
    manager.complete(pending_of(manager, manager.start(ORG_A, None, return_hint=None)), "code-1")
    assert manager.access(ORG_A, None, None).token == "at-1"  # access token của lần đổi code
    now[0] += 4000  # hết hạn → làm mới
    assert manager.access(ORG_A, None, None).token == "at-2" and manager.access(ORG_A, None, None).token == "at-2"
    assert calls["refresh"] == 1
    now[0] += 4000  # làm mới lần hai → invalid_grant
    with pytest.raises(kit_errors.ConnectorError) as expired:
        manager.access(ORG_A, None, None)
    assert expired.value.code == "account_reauth_required" and "rt-secret" not in expired.value.message
    assert manager.status(ORG_A)["status"] == "reauth_required"
    # Kết nối lại rồi ngắt: thu hồi đúng refresh token với Google, xóa bản ghi.
    manager.complete(pending_of(manager, manager.start(ORG_A, None, return_hint=None)), "code-2")
    assert manager.disconnect(ORG_A)["revoked"] is True
    assert [http.form(index) for index in http.to(REVOKE)][-1]["token"] == "rt-secret"
    with pytest.raises(kit_errors.ConnectorError) as gone:
        manager.access(ORG_A, None, None)
    assert gone.value.code == "account_not_connected"


# --- Spec 057: đúng tài khoản Google khi kết nối tài khoản cá nhân ---

EXPECTED = "nguoi-dung.s057@example.test"


def start_personal(running, org, **extra):
    body = {"return_hint": "google-personal", "subject": "user-s057"} | extra
    return httpx2.post(f"{running.origin}/admin/oauth/start", json=body, headers=auth(running, org))


def test_login_hint_and_other_account_is_rejected_without_storing():
    http = FakeGoogle({TOKEN: token_reply(email="tai-khoan-khac@example.test", refresh="rt-khac"), REVOKE: {}})
    manager = manager_for(http)
    url = manager.start(ORG_A, "user-s057", return_hint="google-personal", expected_label=EXPECTED)
    assert dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["login_hint"] == EXPECTED
    pending = pending_of(manager, url)
    assert (pending.subject, pending.expected_label) == ("user-s057", EXPECTED)
    with pytest.raises(kit_errors.OAuthFlowError) as mismatch:
        manager.complete(pending, "code-1")
    assert mismatch.value.code == "account_mismatch"
    assert http.form(http.to(REVOKE)[0])["token"] == "rt-khac"
    assert manager.status(ORG_A, "user-s057")["status"] == "not_connected"


def test_same_account_any_case_connects():
    http = FakeGoogle({TOKEN: token_reply(email="Nguoi-Dung.S057@Example.test")})
    manager = manager_for(http)
    pending = pending_of(manager, manager.start(ORG_A, "user-s057", return_hint=None, expected_label=EXPECTED))
    assert manager.complete(pending, "code-1")["label"] == EXPECTED  # email chuẩn hóa chữ thường
    assert manager.status(ORG_A, "user-s057")["status"] == "connected"


def test_personal_link_with_expected_email_and_return_path_through_fake_flow(google):
    started = start_personal(google, ORG_A, expected_email="Nguoi-Dung.S057@example.test",
                             return_path="/api/v1/back?next=%2Fchat")
    assert started.status_code == 200, started.text
    url = started.json()["authorization_url"]
    assert dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["login_hint"] == EXPECTED
    text, links = consent_links(url)
    # Như Google chọn sẵn tài khoản theo login_hint: tài khoản yêu cầu đứng đầu, các tài khoản khác vẫn chọn được.
    assert links[0][0] == f"Cho phép bằng {EXPECTED}" and DEMO in text
    other = next(href for label, href in links if label == f"Cho phép bằng {DEMO}")
    back = httpx2.get(other)
    assert back.status_code == 303
    assert back.headers["location"] == ("http://127.0.0.1:5999/api/v1/back?next=%2Fchat&connector=google-personal"
                                        "&oauth=error&reason=account_mismatch")
    assert status_of(google, ORG_A, "user-s057")["status"] == "not_connected"
    assert len(google.workspace.sim.revoked_tokens) == 1
    # Lần sau chọn đúng tài khoản → kết nối (không return_path → trang Kết nối như cũ).
    _, links = consent_links(start_personal(google, ORG_A, expected_email=EXPECTED).json()["authorization_url"])
    assert httpx2.get(links[0][1]).headers["location"] == (
        f"{RETURN_URL}?connector=google-personal&oauth=connected&account={account_id(EXPECTED)}")
    status = status_of(google, ORG_A, "user-s057")
    assert (status["status"], status["email"]) == ("connected", EXPECTED)
    # Hủy ở màn đồng ý → về đường dẫn trả về với oauth=denied; tài khoản đang kết nối giữ nguyên.
    _, links = consent_links(start_personal(google, ORG_A, expected_email=EXPECTED, return_path="/x").json()
                             ["authorization_url"])
    assert httpx2.get(links[-1][1]).headers["location"] == "http://127.0.0.1:5999/x?connector=google-personal&oauth=denied"
    assert status_of(google, ORG_A, "user-s057")["status"] == "connected"


def test_personal_link_without_expected_email_and_field_validation(google):
    url = start_personal(google, ORG_A).json()["authorization_url"]
    assert "login_hint" not in url
    _, links = consent_links(url)
    assert httpx2.get(links[0][1]).headers["location"].endswith(f"oauth=connected&account={account_id(DEMO)}")
    assert status_of(google, ORG_A, "user-s057")["email"] == DEMO
    listed = httpx2.get(f"{google.origin}/admin/oauth/subjects", headers=auth(google, ORG_A)).json()
    assert listed == {"mode": "fake", "subjects": [{"subject": "user-s057", "status": "connected", "email": DEMO,
                                                    "write_access": True}]}
    for extra in ({"expected_email": "khong-phai-email"}, {"expected_email": 5},
                  {"return_path": "https://evil.example.test/x"}, {"return_path": "//evil.example.test"},
                  {"return_path": "/a\\b"}, {"return_path": "/a b"}, {"return_path": "/a#b"}):
        assert start_personal(google, ORG_A, **extra).status_code == 400, extra
    # expected_email chỉ cho tài khoản cá nhân.
    org_start = httpx2.post(f"{google.origin}/admin/oauth/start",
                            json={"return_hint": "google-workspace", "expected_email": EXPECTED},
                            headers=auth(google, ORG_A))
    assert org_start.status_code == 400


# --- Hồ sơ scope Drive (ADR 025) ---


def test_picked_profile_asks_drive_file_and_keeps_old_accounts_readable(monkeypatch):
    workspace = server.FakeWorkspace(profile="picked")
    running = server.start_in_thread(workspace)
    try:
        url, _ = start(running, ORG_A)
        scopes = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["scope"].split()
        assert google_accounts.DRIVE_FILE in scopes and google_accounts.DRIVE_READONLY not in scopes
        assert link_fake_account(running, ORG_A).status_code == 303
        status = status_of(running, ORG_A)
        assert (status["status"], status["write_access"]) == ("connected", True)
    finally:
        running.stop()
    assert google_accounts.scope_profile("") == "full"
    with pytest.raises(SystemExit):
        google_accounts.scope_profile("all")


# --- Nhập kho token cũ (Spec 018/032 → Spec 131) ---


def test_legacy_store_is_imported_once_and_renamed(tmp_path):
    key = Fernet.generate_key().decode()
    path = tmp_path / "tokens.enc"
    old = {ORG_A: {"status": "connected", "email": "Admin@Example.test", "refresh_token": "rt-org",
                   "scopes": [*READ, *WRITE], "updated_at": 100.0},
           f"{ORG_A}/user-a": {"status": "reauth_required", "email": "user-a@example.test"},
           # Bản ghi trước Spec 023: không có `scopes` → chỉ quyền đọc cũ.
           ORG_B: {"status": "connected", "email": "b@example.test", "refresh_token": "rt-b"},
           "ORG SAI": {"status": "connected", "email": "x@example.test", "refresh_token": "rt-x"}}
    path.write_bytes(Fernet(key.encode()).encrypt(json.dumps(old).encode()))
    manager = manager_for(FakeGoogle({}))
    lines = []
    assert google_accounts.import_legacy_store(path, key, manager, log=lines.append) == 3
    assert not path.exists() and (tmp_path / "tokens.enc.imported").exists() and "3 tài khoản" in lines[0]
    status = manager.status(ORG_A)
    assert (status["status"], status["email"], status["write_access"]) == ("connected", "admin@example.test", True)
    ((_, record),) = manager.records(ORG_A)
    assert record["credentials"] == {"refresh_token": "rt-org"} and record["imported_from"] == "legacy_store"
    assert manager.status(ORG_A, "user-a")["status"] == "reauth_required"
    assert manager.status(ORG_B)["write_access"] is False
    # Chạy lại: không còn file cũ → không làm gì; sai khóa → dừng khởi động.
    assert google_accounts.import_legacy_store(path, key, manager) == 0
    path.write_bytes(Fernet(key.encode()).encrypt(b"{}"))
    with pytest.raises(SystemExit):
        google_accounts.import_legacy_store(path, Fernet.generate_key().decode(), manager)


# --- Cấu hình ---


def test_server_env_file_fills_only_unset_variables(monkeypatch, tmp_path):
    path = tmp_path / "server.env"
    path.write_text("# ghi chú\nCAI_TEST_MCP_A=\"gia-tri-a\"\nexport CAI_TEST_MCP_B=b\nCAI_TEST_MCP_C=\nkhong-hop-le\n",
                    encoding="utf-8")
    monkeypatch.delenv("CAI_TEST_MCP_A", raising=False)
    monkeypatch.setenv("CAI_TEST_MCP_B", "tu-shell")
    monkeypatch.delenv("CAI_TEST_MCP_C", raising=False)
    assert server.load_env_file(path) == ["CAI_TEST_MCP_A"]
    import os

    assert (os.environ["CAI_TEST_MCP_A"], os.environ["CAI_TEST_MCP_B"]) == ("gia-tri-a", "tu-shell")
    assert "CAI_TEST_MCP_C" not in os.environ
    monkeypatch.delenv("CAI_TEST_MCP_A")


def test_mode_resolution_and_oauth_config_is_required(monkeypatch, tmp_path):
    for name in (server.AUTH_ENV, server.FAKE_ENV, server.KEY_FILE_ENV, server.CLIENT_ID_ENV,
                 server.CLIENT_SECRET_ENV, server.STORE_KEY_ENV, server.STORE_FILE_ENV, server.ACCOUNTS_FILE_ENV,
                 google_accounts.SCOPE_PROFILE_ENV, kit_vault.VAULT_ENV):
        monkeypatch.delenv(name, raising=False)
    assert server.resolve_mode() == "oauth"
    assert server.resolve_mode(fake=True) == "fake"
    monkeypatch.setenv(server.KEY_FILE_ENV, "C:/ngoai-repo/key.json")
    assert server.resolve_mode() == "service_account"  # hành vi Spec 016 giữ nguyên
    monkeypatch.setenv(server.AUTH_ENV, "oauth")
    assert server.resolve_mode() == "oauth"
    monkeypatch.setenv(server.AUTH_ENV, "khac")
    with pytest.raises(SystemExit):
        server.resolve_mode()
    with pytest.raises(SystemExit, match=server.CLIENT_ID_ENV):
        server.workspace_from_env("oauth")
    monkeypatch.setenv(server.CLIENT_ID_ENV, "client-1")
    monkeypatch.setenv(server.CLIENT_SECRET_ENV, "secret-1")
    with pytest.raises(SystemExit, match=server.STORE_KEY_ENV):
        server.workspace_from_env("oauth")
    monkeypatch.setenv(server.STORE_KEY_ENV, Fernet.generate_key().decode())
    monkeypatch.setenv(server.ACCOUNTS_FILE_ENV, str(tmp_path / "accounts.enc"))
    monkeypatch.setenv(server.STORE_FILE_ENV, str(tmp_path / "khong-co.enc"))
    monkeypatch.setenv(google_accounts.SCOPE_PROFILE_ENV, "picked")
    workspace = server.workspace_from_env("oauth")
    assert (workspace.mode, workspace.profile) == ("oauth", "picked")
    assert workspace.manager.provider.config.redirect_uri == server.DEFAULT_REDIRECT_URI
    assert google_accounts.DRIVE_READONLY not in workspace.manager.product.scopes
    with pytest.raises(RuntimeError):
        with pytest.MonkeyPatch.context() as patch:
            patch.delenv(GOOGLE_TOKEN_ENV)
            server.GoogleServer()
