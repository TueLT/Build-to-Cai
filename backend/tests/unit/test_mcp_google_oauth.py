"""MCP server Google — kết nối bằng OAuth của org (Spec 018): bearer, luồng OAuth giả, state, cách ly org,
`invalid_grant`, thu hồi, lưu token mã hóa, và client quản trị phía cAI (`integrations.mcp_account`).

Không gọi Google: server chạy chế độ fake (OAuth giả) trong thread; `GoogleOAuthClient` thật chỉ chạy với HTTP giả.
"""

import base64
import json
import urllib.error
import urllib.parse
from io import BytesIO

import httpx2
import pytest

from integrations import mcp_account
from integrations.mcp_client import McpCallError, McpSettings, call_tool, remote_error_code, resolve_server, result_text
from integrations.mcp_directory import load_directory
from template.connectors import McpParams
from tests.mcp_support import GOOGLE_TOKEN_ENV, link_fake_account, load_google_server, use_directory

server = load_google_server()
oauth = server.sys.modules["oauth"]
SETTINGS = McpSettings(timeout_seconds=10, max_response_bytes=1_000_000, max_output_chars=8000)
ORG_A, ORG_B = "org-oauth-a", "org-oauth-b"
RETURN_URL = "http://127.0.0.1:5999/connections"


@pytest.fixture
def google(monkeypatch, tmp_path):
    """Server fake riêng cho từng test (trạng thái token sạch) + danh mục trỏ tới nó."""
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


def start(running, org, hint="google-workspace"):
    response = httpx2.post(f"{running.origin}/admin/oauth/start", json={"return_hint": hint}, headers=auth(running, org))
    assert response.status_code == 200, response.text
    url = response.json()["authorization_url"]
    return url, urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["state"][0]


# --- Bearer token chia sẻ (acceptance 3) ---


def test_every_request_needs_the_shared_bearer_except_callback(google):
    mcp_body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    for headers in ({}, {"Authorization": "Bearer sai"}, {"Authorization": google.token}):
        assert httpx2.post(google.url, json=mcp_body, headers=headers).status_code == 401
        assert httpx2.get(f"{google.origin}/admin/oauth/status", headers=headers | {"X-Cai-Org-Id": ORG_A}
                          ).status_code == 401
        assert httpx2.post(f"{google.origin}/admin/oauth/start", json={}, headers=headers).status_code == 401
        assert httpx2.post(f"{google.origin}/admin/oauth/disconnect", headers=headers).status_code == 401
    ok = httpx2.get(f"{google.origin}/admin/oauth/status", headers=auth(google, ORG_A))
    assert ok.status_code == 200 and ok.json() == {"mode": "fake", "status": "not_connected", "email": None,
                                                      "write_access": False}
    # Header org sai dạng → 400; callback không cần bearer nhưng state phải hợp lệ.
    assert httpx2.get(f"{google.origin}/admin/oauth/status", headers=auth(google, "ORG/../x")).status_code == 400
    assert httpx2.get(f"{google.origin}/oauth/callback", params={"state": "khong-co", "code": "x"}).status_code == 400
    # Client của cAI thiếu bearer: danh mục khai auth_ref nhưng env trống → không gọi được.
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv(GOOGLE_TOKEN_ENV, "")
        with pytest.raises(McpCallError) as missing:
            call(ORG_A)
    assert missing.value.code == "credential_missing"


# --- Luồng OAuth giả + state (acceptance 1–2) ---


def test_fake_oauth_flow_connects_org_and_redirects_back(google):
    url, state = start(google, ORG_A)
    assert url.startswith(f"{google.origin}/oauth/fake-consent?")
    consent = httpx2.get(url)
    assert consent.status_code == 200 and "Cho phép" in consent.text and oauth.FAKE_ACCOUNT_EMAIL in consent.text
    allow = urllib.parse.urljoin(url, consent.text.split('href="')[1].split('"')[0].replace("&amp;", "&"))
    back = httpx2.get(allow)
    assert back.status_code == 303
    assert back.headers["location"] == f"{RETURN_URL}?connector=google-workspace&oauth=connected"
    status = httpx2.get(f"{google.origin}/admin/oauth/status", headers=auth(google, ORG_A)).json()
    assert status == {"mode": "fake", "status": "connected", "email": oauth.FAKE_ACCOUNT_EMAIL, "write_access": True}
    # State dùng một lần: gọi lại callback bị từ chối, không đổi trạng thái.
    assert httpx2.get(allow).status_code == 400
    assert httpx2.get(f"{google.origin}/oauth/fake-consent", params={"state": state}).status_code == 400
    error, body = call(ORG_A)
    assert not error.is_error and body["files"][0]["file_id"] == "fake-doc-quy-trinh-may-in"


def test_callback_rejects_unknown_expired_and_reused_state_and_reports_denial(google):
    assert httpx2.get(f"{google.origin}/oauth/callback", params={"code": "fake-code-1"}).status_code == 400
    _, state = start(google, ORG_A)
    denied = httpx2.get(f"{google.origin}/oauth/callback", params={"state": state, "error": "access_denied"})
    assert denied.status_code == 303 and denied.headers["location"].endswith("oauth=denied")
    assert httpx2.get(f"{google.origin}/oauth/callback", params={"state": state, "code": "fake-code-1"}).status_code == 400
    _, state = start(google, ORG_A)
    bad_code = httpx2.get(f"{google.origin}/oauth/callback", params={"state": state, "code": "khong-phai-fake"})
    assert bad_code.headers["location"].endswith("oauth=error&reason=token_exchange_failed")
    # Hết hạn: phiên đăng nhập có đồng hồ giả.
    now = [1000.0]
    sessions = oauth.LoginSessions(ttl_seconds=600, clock=lambda: now[0])
    expired, _ = sessions.create(ORG_A, None)
    now[0] += 601
    assert sessions.consume(expired) is None and sessions.peek(expired) is None
    fresh, verifier = sessions.create(ORG_A, "google-workspace")
    assert sessions.consume(fresh) == (ORG_A, None, verifier, "google-workspace", None, None)
    assert sessions.consume(fresh) is None
    for field in ({"return_hint": "../evil"}, {"return_hint": "https://evil.example"}):
        assert httpx2.post(f"{google.origin}/admin/oauth/start", json=field,
                           headers=auth(google, ORG_A)).status_code == 400
    assert httpx2.get(f"{google.origin}/admin/oauth/status", headers=auth(google, ORG_A)).json()["status"] == \
        "not_connected"


# --- Cách ly org (acceptance 6), chưa kết nối (acceptance 3) ---


def test_each_org_has_its_own_token(google):
    assert link_fake_account(google, ORG_A).status_code == 303
    result, body = call(ORG_B)
    assert result.is_error and body["error"]["code"] == "google_not_connected"
    assert remote_error_code(result) == "google_not_connected"
    result, _ = call(None)  # không có header org → không dùng token của org nào
    assert result.is_error and remote_error_code(result) == "google_not_connected"
    assert not call(ORG_A)[0].is_error
    record_a = google.accounts.store.get(ORG_A)
    assert link_fake_account(google, ORG_B).status_code == 303
    assert google.accounts.store.get(ORG_B)["refresh_token"] != record_a["refresh_token"]
    # Ngắt org B không đụng org A.
    assert httpx2.post(f"{google.origin}/admin/oauth/disconnect", headers=auth(google, ORG_B)).status_code == 200
    assert not call(ORG_A)[0].is_error
    assert call(ORG_B)[1]["error"]["code"] == "google_not_connected"


# --- invalid_grant (acceptance 4) và ngắt kết nối (acceptance 5) ---


def test_invalid_grant_drops_token_and_asks_to_reconnect(google):
    assert link_fake_account(google, ORG_A).status_code == 303
    google.workspace.fake_client.expire_all()
    result, body = call(ORG_A)
    assert result.is_error and body["error"]["code"] == "google_reauth_required"
    record = google.accounts.store.get(ORG_A)
    assert record["status"] == "reauth_required" and "refresh_token" not in record
    status = httpx2.get(f"{google.origin}/admin/oauth/status", headers=auth(google, ORG_A)).json()
    assert status == {"mode": "fake", "status": "reauth_required", "email": oauth.FAKE_ACCOUNT_EMAIL,
                      "write_access": False}
    google.workspace.fake_client.reset()
    assert call(ORG_A)[1]["error"]["code"] == "google_reauth_required"  # không tự kết nối lại
    assert link_fake_account(google, ORG_A).status_code == 303
    assert not call(ORG_A)[0].is_error


def test_disconnect_revokes_and_deletes_token(google):
    assert link_fake_account(google, ORG_A).status_code == 303
    refresh = google.accounts.store.get(ORG_A)["refresh_token"]
    response = httpx2.post(f"{google.origin}/admin/oauth/disconnect", headers=auth(google, ORG_A))
    assert response.status_code == 200
    assert response.json() == {"mode": "fake", "status": "not_connected", "email": None, "had_account": True,
                               "revoked": True}
    assert google.workspace.fake_client.revoked == [refresh]
    assert google.accounts.store.get(ORG_A) is None
    assert call(ORG_A)[1]["error"]["code"] == "google_not_connected"


# --- Client quản trị phía cAI (integrations.mcp_account) ---


def test_cai_account_client_uses_bearer_org_header_and_validates_urls(google):
    entry = load_directory().get("google-workspace")
    assert entry.org_oauth and entry.auth_ref == f"env:{GOOGLE_TOKEN_ENV}"
    assert mcp_account.account_status(entry, ORG_A, environment="test") == mcp_account.AccountStatus(
        "not_connected", write_access=False)
    url = mcp_account.start_link(entry, ORG_A, return_hint="google-workspace", environment="test")
    assert url.startswith(f"{google.origin}/oauth/fake-consent?state=")
    assert link_fake_account(google, ORG_A).status_code == 303
    assert mcp_account.account_status(entry, ORG_A, environment="test") == mcp_account.AccountStatus(
        "connected", oauth.FAKE_ACCOUNT_EMAIL, write_access=True)
    assert mcp_account.account_status(entry, ORG_B, environment="test").status == "not_connected"
    assert mcp_account.unlink(entry, ORG_A, environment="test") == mcp_account.UnlinkResult(True, True, True)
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
        status = httpx2.get(f"{running.origin}/admin/oauth/status", headers=auth(running, ORG_A)).json()
        assert status == {"mode": "service_account", "status": "connected", "email": "reader@example.test",
                          "write_access": True}
        started = httpx2.post(f"{running.origin}/admin/oauth/start", json={}, headers=auth(running, ORG_A))
        assert started.status_code == 409 and started.json()["error"]["code"] == "oauth_not_enabled"
        entry = load_directory().get("google-workspace")
        assert mcp_account.unlink(entry, ORG_A, environment="test") == mcp_account.UnlinkResult(False)
        assert not call(ORG_A)[0].is_error  # service account: mọi org dùng chung, như Spec 016
    finally:
        running.stop()


# --- Client OAuth thật với HTTP giả (không gọi Google) ---


class _Response(BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeGoogle:
    def __init__(self, routes):
        self.routes = routes
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        for prefix, reply in self.routes:
            if request.full_url.startswith(prefix):
                reply = reply(request) if callable(reply) else reply
                if isinstance(reply, tuple):
                    raise urllib.error.HTTPError(request.full_url, reply[0], "err", {},
                                                 BytesIO(json.dumps(reply[1]).encode()))
                return _Response(json.dumps(reply).encode())
        raise AssertionError(f"URL không mong đợi: {request.full_url}")

    def form(self, index):
        return dict(urllib.parse.parse_qsl(self.requests[index].data.decode()))


def _id_token(email):
    payload = base64.urlsafe_b64encode(json.dumps({"email": email, "aud": "client-1"}).encode()).rstrip(b"=").decode()
    return f"eyJhbGciOiJSUzI1NiJ9.{payload}.sig"


SCOPE = ("openid email https://www.googleapis.com/auth/drive.readonly "
         "https://www.googleapis.com/auth/spreadsheets.readonly https://www.googleapis.com/auth/calendar.readonly")


def test_google_oauth_client_uses_pkce_offline_access_and_read_write_scopes():
    http = FakeGoogle([(oauth.TOKEN_URL, {"access_token": "at-1", "refresh_token": "rt-1", "expires_in": 3599,
                                          "scope": SCOPE, "id_token": _id_token("agent@example.test")})])
    client = oauth.GoogleOAuthClient("client-1", "secret-1", "http://127.0.0.1:8766/oauth/callback", opener=http)
    accounts = oauth.OrgAccounts(client, oauth.MemoryTokenStore())
    url = accounts.start(ORG_A, "google-workspace")
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert url.startswith(oauth.AUTH_URL + "?")
    assert (query["response_type"], query["access_type"], query["prompt"], query["code_challenge_method"]) == (
        "code", "offline", "consent", "S256")
    assert query["scope"].split() == ["openid", "email", "https://www.googleapis.com/auth/drive.readonly",
                                      "https://www.googleapis.com/auth/spreadsheets.readonly",
                                      "https://www.googleapis.com/auth/calendar.readonly",
                                      "https://www.googleapis.com/auth/spreadsheets",
                                      "https://www.googleapis.com/auth/drive.file",
                                      "https://www.googleapis.com/auth/calendar.events"]
    assert "secret-1" not in url
    org, subject, verifier, hint, expected, return_path = accounts.sessions.consume(query["state"])
    assert (expected, return_path, "login_hint" in query) == (None, None, False)
    assert oauth.pkce_challenge(verifier) == query["code_challenge"] and (org, hint) == (ORG_A, "google-workspace")
    assert accounts.complete(ORG_A, None, "code-1", verifier) == "agent@example.test"
    sent = http.form(0)
    assert (sent["grant_type"], sent["code"], sent["code_verifier"]) == ("authorization_code", "code-1", verifier)
    # Google chỉ cấp scope đọc (SCOPE): vẫn kết nối, đọc được; chưa có quyền ghi (Spec 023).
    assert accounts.status(ORG_A) == {"status": "connected", "email": "agent@example.test", "write_access": False}


def test_google_oauth_client_refuses_missing_scope_and_revokes():
    narrow = "openid email https://www.googleapis.com/auth/drive.readonly"
    http = FakeGoogle([(oauth.TOKEN_URL, {"access_token": "at-1", "refresh_token": "rt-1", "scope": narrow,
                                          "id_token": _id_token("agent@example.test")}),
                       (oauth.REVOKE_URL, {})])
    client = oauth.GoogleOAuthClient("client-1", "secret-1", "http://127.0.0.1:8766/oauth/callback", opener=http)
    with pytest.raises(oauth.OAuthError) as refused:
        client.exchange("code-1", "v" * 64)
    assert refused.value.code == "insufficient_scope"
    assert http.requests[-1].full_url == oauth.REVOKE_URL and http.form(1) == {"token": "rt-1"}


def test_invalid_grant_on_refresh_and_revoke_on_disconnect_with_real_client():
    calls = {"refresh": 0}

    def token_endpoint(request):
        form = dict(urllib.parse.parse_qsl(request.data.decode()))
        if form["grant_type"] == "refresh_token":
            calls["refresh"] += 1
            return (400, {"error": "invalid_grant"}) if calls["refresh"] > 1 else {"access_token": "at-2",
                                                                                   "expires_in": 3600}
        return {"access_token": "at-1", "refresh_token": "rt-secret", "scope": SCOPE,
                "id_token": _id_token("agent@example.test")}

    http = FakeGoogle([(oauth.TOKEN_URL, token_endpoint), (oauth.REVOKE_URL, {})])
    client = oauth.GoogleOAuthClient("client-1", "secret-1", "http://127.0.0.1:8766/oauth/callback", opener=http)
    now = [0.0]
    accounts = oauth.OrgAccounts(client, oauth.MemoryTokenStore(), clock=lambda: now[0])
    accounts.complete(ORG_A, None, "code-1", "v" * 64)
    assert accounts.access_token(ORG_A) == "at-2" and accounts.access_token(ORG_A) == "at-2"  # cache
    assert calls["refresh"] == 1
    now[0] += 4000  # access token hết hạn → làm mới → invalid_grant
    with pytest.raises(server.BackendError) as expired:
        accounts.access_token(ORG_A)
    assert expired.value.code == "google_reauth_required" and "rt-secret" not in expired.value.message
    assert accounts.status(ORG_A)["status"] == "reauth_required"
    assert "refresh_token" not in accounts.store.get(ORG_A)
    # Kết nối lại rồi ngắt: thu hồi đúng refresh token với Google, xóa bản ghi.
    accounts.complete(ORG_A, None, "code-2", "v" * 64)
    assert accounts.disconnect(ORG_A) == {"status": "not_connected", "email": None, "had_account": True,
                                          "revoked": True}
    revoke = [r for r in http.requests if r.full_url == oauth.REVOKE_URL]
    assert len(revoke) == 1 and dict(urllib.parse.parse_qsl(revoke[0].data.decode())) == {"token": "rt-secret"}
    assert accounts.store.get(ORG_A) is None
    with pytest.raises(server.BackendError) as gone:
        accounts.access_token(ORG_A)
    assert gone.value.code == "google_not_connected"


# --- Lưu token mã hóa, cấu hình ---


def test_encrypted_store_round_trip_without_plaintext(tmp_path):
    from cryptography.fernet import Fernet

    key = Fernet.generate_key().decode()
    path = tmp_path / "tokens.enc"
    store = oauth.EncryptedFileTokenStore(path, key)
    store.put(ORG_A, {"status": "connected", "email": "agent@example.test", "refresh_token": "rt-plain-secret"})
    raw = path.read_bytes()
    assert b"rt-plain-secret" not in raw and b"agent@example.test" not in raw
    assert oauth.EncryptedFileTokenStore(path, key).get(ORG_A)["refresh_token"] == "rt-plain-secret"
    with pytest.raises(oauth.OAuthError) as wrong:
        oauth.EncryptedFileTokenStore(path, Fernet.generate_key().decode())
    assert wrong.value.code == "store_unreadable"
    with pytest.raises(oauth.OAuthError):
        oauth.EncryptedFileTokenStore(path, "khong-phai-khoa")
    store.delete(ORG_A)
    assert oauth.EncryptedFileTokenStore(path, key).get(ORG_A) is None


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


def test_mode_resolution_and_oauth_config_is_required(monkeypatch):
    for name in (server.AUTH_ENV, server.FAKE_ENV, server.KEY_FILE_ENV, server.CLIENT_ID_ENV,
                 server.CLIENT_SECRET_ENV, server.STORE_KEY_ENV):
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
    with pytest.raises(RuntimeError):
        with pytest.MonkeyPatch.context() as patch:
            patch.delenv(GOOGLE_TOKEN_ENV)
            server.GoogleServer()


# --- Spec 057 (06/10/2026): đúng tài khoản Google khi kết nối tài khoản cá nhân ---

EXPECTED = "nguoi-dung.s057@example.test"


def start_personal(running, org, **extra):
    body = {"return_hint": "google-personal", "subject": "user-s057"} | extra
    return httpx2.post(f"{running.origin}/admin/oauth/start", json=body, headers=auth(running, org))


def consent_links(url):
    page = httpx2.get(url)
    assert page.status_code == 200, page.text
    hrefs = [part.split('"')[0].replace("&amp;", "&") for part in page.text.split('href="')[1:]]
    return page.text, [urllib.parse.urljoin(url, href) for href in hrefs]


def personal_status(running, org):
    return httpx2.get(f"{running.origin}/admin/oauth/status", params={"subject": "user-s057"},
                      headers=auth(running, org)).json()


def test_google_client_adds_login_hint_and_rejects_other_account_without_storing():
    http = FakeGoogle([(oauth.TOKEN_URL, {"access_token": "at-1", "refresh_token": "rt-khac", "scope": SCOPE,
                                          "id_token": _id_token("tai-khoan-khac@example.test")}),
                       (oauth.REVOKE_URL, {})])
    client = oauth.GoogleOAuthClient("client-1", "secret-1", "http://127.0.0.1:8766/oauth/callback", opener=http)
    accounts = oauth.OrgAccounts(client, oauth.MemoryTokenStore())
    url = accounts.start(ORG_A, "google-personal", "user-s057", expected_email=EXPECTED)
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert query["login_hint"] == EXPECTED
    pending = accounts.sessions.consume(query["state"])
    assert (pending.subject, pending.expected_email) == ("user-s057", EXPECTED)
    with pytest.raises(oauth.OAuthError) as mismatch:
        accounts.complete(ORG_A, "user-s057", "code-1", pending.verifier, expected_email=pending.expected_email)
    assert mismatch.value.code == "account_mismatch"
    # Token vừa nhận bị thu hồi, không lưu gì.
    assert http.requests[-1].full_url == oauth.REVOKE_URL and http.form(len(http.requests) - 1) == {"token": "rt-khac"}
    assert accounts.status(ORG_A, "user-s057")["status"] == "not_connected"


def test_google_client_same_account_any_case_connects():
    http = FakeGoogle([(oauth.TOKEN_URL, {"access_token": "at-1", "refresh_token": "rt-1", "scope": SCOPE,
                                          "id_token": _id_token("Nguoi-Dung.S057@Example.test")})])
    client = oauth.GoogleOAuthClient("client-1", "secret-1", "http://127.0.0.1:8766/oauth/callback", opener=http)
    accounts = oauth.OrgAccounts(client, oauth.MemoryTokenStore())
    assert accounts.complete(ORG_A, "user-s057", "code-1", "v" * 64, expected_email=EXPECTED) == \
        "Nguoi-Dung.S057@Example.test"
    assert accounts.status(ORG_A, "user-s057")["status"] == "connected"


def test_personal_link_with_expected_email_and_return_path_through_fake_flow(google):
    started = start_personal(google, ORG_A, expected_email="Nguoi-Dung.S057@example.test",
                             return_path="/api/v1/back?next=%2Fchat")
    assert started.status_code == 200, started.text
    url = started.json()["authorization_url"]
    assert dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["login_hint"] == EXPECTED
    text, (_, _, other) = consent_links(url)
    assert EXPECTED in text and oauth.FAKE_ACCOUNT_EMAIL in text
    # Chọn tài khoản khác → không lưu, thu hồi, về đường dẫn trả về với account_mismatch.
    back = httpx2.get(other)
    assert back.status_code == 303
    assert back.headers["location"] == ("http://127.0.0.1:5999/api/v1/back?next=%2Fchat&connector=google-personal"
                                        "&oauth=error&reason=account_mismatch")
    assert personal_status(google, ORG_A)["status"] == "not_connected"
    assert len(google.workspace.fake_client.revoked) == 1
    # Lần sau chọn đúng tài khoản → kết nối (không return_path → trang Kết nối như cũ).
    _, (allow, _, _) = consent_links(start_personal(google, ORG_A, expected_email=EXPECTED).json()
                                     ["authorization_url"])
    assert httpx2.get(allow).headers["location"] == f"{RETURN_URL}?connector=google-personal&oauth=connected"
    status = personal_status(google, ORG_A)
    assert (status["status"], status["email"]) == ("connected", EXPECTED)
    # Hủy ở màn đồng ý → về đường dẫn trả về với oauth=denied; tài khoản đang kết nối giữ nguyên.
    _, (_, deny, _) = consent_links(start_personal(google, ORG_A, expected_email=EXPECTED,
                                                   return_path="/x").json()["authorization_url"])
    assert httpx2.get(deny).headers["location"] == "http://127.0.0.1:5999/x?connector=google-personal&oauth=denied"
    assert personal_status(google, ORG_A)["status"] == "connected"


def test_personal_link_without_expected_email_keeps_old_behaviour_and_validates_fields(google):
    url = start_personal(google, ORG_A).json()["authorization_url"]
    assert "login_hint" not in url
    _, links = consent_links(url)
    assert len(links) == 2  # Cho phép · Từ chối
    assert httpx2.get(links[0]).headers["location"].endswith("oauth=connected")
    assert personal_status(google, ORG_A)["email"] == oauth.FAKE_ACCOUNT_EMAIL
    for extra in ({"expected_email": "khong-phai-email"}, {"expected_email": 5},
                  {"return_path": "https://evil.example.test/x"}, {"return_path": "//evil.example.test"},
                  {"return_path": "/a\\b"}, {"return_path": "/a b"}, {"return_path": "/a#b"}):
        assert start_personal(google, ORG_A, **extra).status_code == 400, extra
    # expected_email chỉ cho tài khoản cá nhân.
    org_start = httpx2.post(f"{google.origin}/admin/oauth/start",
                            json={"return_hint": "google-workspace", "expected_email": EXPECTED},
                            headers=auth(google, ORG_A))
    assert org_start.status_code == 400
