"""Google Picker trên server Google (Spec 131 §5, ADR 025): link trang chọn file (bearer, state niêm phong một lần,
`purpose: picker`), trang Picker giả và thật, lưu mục đã chọn thành tài sản của tài khoản (`drive_file` /
`drive_folder`, `contents: listed | picked_only`), và hồ sơ `picked` chỉ thấy mục đã chọn.

Không gọi Google: server chạy chế độ fake trong thread; trang Picker thật chỉ được kiểm HTML, CSP và cấu hình.
"""

import json
import urllib.parse

import httpx2
import pytest

from integrations.mcp_client import McpSettings, call_tool, resolve_server, result_text
from template.connectors import McpParams
from tests.mcp_support import GOOGLE_TOKEN_ENV, link_fake_account, load_google_server, use_directory

server = load_google_server()
picker = server.sys.modules["google_picker"]
google_accounts = server.sys.modules["google_accounts"]
kit_accounts = server.sys.modules["connector_kit.accounts"]
SETTINGS = McpSettings(timeout_seconds=10, max_response_bytes=1_000_000, max_output_chars=8000)
ORG = "org-picker-a"
RETURN_URL = "http://127.0.0.1:5999/connections"
DOC = "fake-doc-quy-trinh-may-in"
GSM = "fake-folder-gsm"
GSM_CHILD = "fake-doc-gsm-quy-dinh-khai-thac"
EMPTY = "fake-folder-gsm-trong"


def serve(monkeypatch, tmp_path, *, profile="full"):
    running = server.start_in_thread(server.FakeWorkspace(profile=profile), return_url=RETURN_URL)
    use_directory(monkeypatch, tmp_path, {"google-workspace": running.url})
    return running


@pytest.fixture
def google(monkeypatch, tmp_path):
    running = serve(monkeypatch, tmp_path)
    yield running
    running.stop()


def auth(running, org=ORG):
    return {"Authorization": f"Bearer {running.token}", "X-Cai-Org-Id": org}


def account_of(running, org=ORG, subject=None):
    params = {"subject": subject} if subject else None
    accounts = httpx2.get(f"{running.origin}/admin/accounts", params=params, headers=auth(running, org)).json()
    return accounts["accounts"][0]["account_id"]


def picker_link(running, account, **extra):
    response = httpx2.post(f"{running.origin}{picker.START_PATH}",
                           json={"account_id": account, "return_hint": "google-workspace"} | extra,
                           headers=auth(running))
    assert response.status_code == 200, response.text
    return response.json()


def state_of(url):
    return urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["state"][0]


def pick(running, state, ids, *, as_form=True):
    if as_form:
        return httpx2.post(f"{running.origin}{picker.PICKED_PATH}", content=urllib.parse.urlencode(
            [("state", state)] + [("item", value) for value in ids]),
            headers={"Content-Type": "application/x-www-form-urlencoded"})
    return httpx2.post(f"{running.origin}{picker.PICKED_PATH}",
                       json={"state": state, "items": [{"id": value} for value in ids]})


def assets_of(running, account, subject=None):
    params = {"account_id": account} | ({"subject": subject} if subject else {})
    response = httpx2.get(f"{running.origin}/admin/assets", params=params, headers=auth(running))
    assert response.status_code == 200, response.text
    return response.json()["assets"]


def call(tool, args, org=ORG):
    params = McpParams(server_ref="directory:google-workspace", remote_tool=tool, risk_tier="RX",
                       auth_ref=f"env:{GOOGLE_TOKEN_ENV}")
    result = call_tool(resolve_server(params, environment="test", org_id=org), SETTINGS, tool, args)
    text, _ = result_text(result)
    return result, json.loads(text)


def test_picker_link_needs_bearer_and_a_connected_account(google):
    for headers in ({}, {"Authorization": "Bearer sai", "X-Cai-Org-Id": ORG}):
        assert httpx2.post(f"{google.origin}{picker.START_PATH}", json={}, headers=headers).status_code == 401
    # Trang Picker và đường nhận kết quả là đường của trình duyệt: không cần bearer, nhưng cần state hợp lệ.
    assert httpx2.get(f"{google.origin}{picker.PICKER_PATH}", params={"state": "khong-co"}).status_code == 400
    assert pick(google, "khong-co", [DOC], as_form=False).status_code == 400
    missing = httpx2.post(f"{google.origin}{picker.START_PATH}", json={"account_id": "a" * 16}, headers=auth(google))
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "account_not_connected")
    assert link_fake_account(google, ORG).status_code == 303
    for body, code in (({}, "invalid_account"), ({"account_id": "sai"}, "invalid_account"),
                       ({"account_id": "a" * 16, "subject": "../x"}, "invalid_subject"),
                       ({"account_id": "a" * 16, "return_path": "//evil.example"}, "invalid_body"),
                       ({"account_id": "a" * 16, "return_hint": "Sai Hint"}, "invalid_return_hint")):
        response = httpx2.post(f"{google.origin}{picker.START_PATH}", json=body, headers=auth(google))
        assert (response.status_code, response.json()["error"]["code"]) == (400, code), body
    other = httpx2.post(f"{google.origin}{picker.START_PATH}", json={"account_id": "b" * 16}, headers=auth(google))
    assert (other.status_code, other.json()["error"]["code"]) == (404, "account_not_found")
    link = picker_link(google, account_of(google))
    assert link["picker_url"].startswith(f"{google.origin}{picker.PICKER_PATH}?state=")
    assert link["expires_in"] == kit_accounts.STATE_TTL_SECONDS


def test_fake_picker_saves_files_and_folders_as_account_assets(google):
    link_fake_account(google, ORG)
    account = account_of(google)
    url = picker_link(google, account, return_path="/s/org-picker-a/connections")["picker_url"]
    page = httpx2.get(url)
    assert page.status_code == 200
    assert "no-store" in page.headers["cache-control"] and "default-src 'none'" in page.headers["content-security-policy"]
    # `form-action` áp cả cho chuyển hướng 303 sau khi gửi form: phải cho phép origin trang Kết nối của cAI.
    assert "form-action 'self' http://127.0.0.1:5999" in page.headers["content-security-policy"]
    assert f'value="{DOC}"' in page.text and f'value="{GSM}"' in page.text and "<script" not in page.text
    # Folder trước file trên trang giả, như Picker.
    assert page.text.index(f'value="{GSM}"') < page.text.index(f'value="{DOC}"')
    saved = pick(google, state_of(url), [DOC, GSM, EMPTY, "fake-khong-ton-tai"])
    assert saved.status_code == 303
    back = urllib.parse.urlsplit(saved.headers["location"])
    assert f"{back.scheme}://{back.netloc}{back.path}" == "http://127.0.0.1:5999/s/org-picker-a/connections"
    assert dict(urllib.parse.parse_qsl(back.query)) == {
        "connector": "google-workspace", "picker": "picked", "count": "3", "skipped": "1", "account": account}
    assets = {item["id"]: item for item in assets_of(google, account)}
    assert set(assets) == {DOC, GSM, EMPTY}
    assert (assets[DOC]["kind"], "status" in assets[DOC]) == ("drive_file", False)
    assert (assets[GSM]["kind"], assets[GSM]["status"]) == ("drive_folder", "listed")
    assert assets[EMPTY]["status"] == "picked_only"
    assert assets[DOC]["name"] == "Quy trình xử lý sự cố máy in mạng (tổng hợp)"
    assert assets[DOC]["url"].startswith("https://drive.example.invalid/")
    assert [item["id"] for item in assets_of(google, account) if item["kind"] == "drive_folder"] == [GSM, EMPTY]
    kinds = httpx2.get(f"{google.origin}/admin/assets", params={"account_id": account, "kind": "drive_file"},
                       headers=auth(google)).json()["assets"]
    assert [item["id"] for item in kinds] == [DOC]
    accounts = httpx2.get(f"{google.origin}/admin/accounts", headers=auth(google)).json()["accounts"]
    assert accounts[0]["assets_count"] == 3
    # State dùng một lần; chọn lại cùng file thì không nhân đôi, mục mới lên đầu.
    assert pick(google, state_of(url), [DOC]).status_code == 400
    again = picker_link(google, account)["picker_url"]
    assert pick(google, state_of(again), [GSM_CHILD, DOC], as_form=False).json()["added"] == 2
    assert [item["id"] for item in assets_of(google, account)] == [GSM_CHILD, DOC, GSM, EMPTY]


def test_picked_items_are_validated_and_states_do_not_cross(google):
    link_fake_account(google, ORG)
    account = account_of(google)
    url = picker_link(google, account)["picker_url"]
    state = state_of(url)
    for ids in ([], ["../etc"], [DOC] * 0 + [f"fake-{index}" for index in range(picker.MAX_PER_PICK + 1)]):
        response = pick(google, state, ids, as_form=False)
        assert (response.status_code, response.json()["error"]["code"]) == (400, "invalid_items"), ids
    # State Picker không dùng được ở callback OAuth và ngược lại: mỗi state một việc.
    assert httpx2.get(f"{google.origin}/oauth/google/callback", params={"state": state, "code": "x"}).status_code == 400
    assert httpx2.get(f"{google.origin}/oauth/fake-consent", params={"state": state}).status_code == 400
    login = httpx2.post(f"{google.origin}/admin/oauth/start", json={"return_hint": "google-workspace"},
                        headers=auth(google)).json()["authorization_url"]
    login_state = state_of(login)
    assert httpx2.get(f"{google.origin}{picker.PICKER_PATH}", params={"state": login_state}).status_code == 400
    assert pick(google, login_state, [DOC], as_form=False).status_code == 400
    # State Picker vẫn còn dùng được (lỗi đối số không tiêu state).
    assert pick(google, state, [DOC], as_form=False).json()["added"] == 1
    # Mục không đọc được (chọn bằng tài khoản Google khác) → bỏ qua, không lưu gì.
    other = state_of(picker_link(google, account)["picker_url"])
    skipped = pick(google, other, ["fake-khong-ton-tai"], as_form=False).json()
    assert (skipped["added"], [item["code"] for item in skipped["skipped"]]) == (0, ["not_found"])
    assert "count=0" in skipped["return_url"] and "skipped=1" in skipped["return_url"]


def test_disconnected_or_reauth_account_cannot_open_the_picker(google):
    link_fake_account(google, ORG)
    account = account_of(google)
    url = picker_link(google, account)["picker_url"]
    google.workspace.revoke_all()
    assert call("drive_search", {"query": "máy in", "max_results": 3})[0].is_error
    reauth = httpx2.post(f"{google.origin}{picker.START_PATH}", json={"account_id": account}, headers=auth(google))
    assert (reauth.status_code, reauth.json()["error"]["code"]) == (409, "account_reauth_required")
    response = pick(google, state_of(url), [DOC], as_form=False)
    assert (response.status_code, response.json()["error"]["code"]) == (409, "account_reauth_required")


def test_personal_account_picker_and_assets_by_subject(google):
    link_fake_account(google, ORG, subject="user-a", hint="google-personal")
    account = account_of(google, subject="user-a")
    url = picker_link(google, account, subject="user-a", return_hint="google-personal")["picker_url"]
    assert "connector=google-personal" in pick(google, state_of(url), [DOC]).headers["location"]
    assert [item["id"] for item in assets_of(google, account, subject="user-a")] == [DOC]
    # Không có subject thì là tài khoản của org: org chưa kết nối.
    response = httpx2.get(f"{google.origin}/admin/assets", params={"account_id": account}, headers=auth(google))
    assert (response.status_code, response.json()["error"]["code"]) == (409, "account_not_connected")
    bad = httpx2.get(f"{google.origin}/admin/assets", params={"subject": "../x"}, headers=auth(google))
    assert bad.status_code == 400


def test_picked_profile_sees_only_picked_items_and_files_cai_created(monkeypatch, tmp_path):
    running = serve(monkeypatch, tmp_path, profile="picked")
    try:
        link_fake_account(running, ORG)
        account = account_of(running)
        assert call("drive_search", {"query": "quy", "max_results": 10})[1]["files"] == []
        result, body = call("drive_read", {"file_id": DOC})
        assert result.is_error and body["error"]["code"] == "not_found"
        url = picker_link(running, account)["picker_url"]
        assert pick(running, state_of(url), [DOC, GSM]).status_code == 303
        found = {item["file_id"] for item in call("drive_search", {"query": "quy", "max_results": 10})[1]["files"]}
        # Mục đã chọn và con cháu của thư mục đã chọn (thư mục đọc được bên trong: `listed`); file khác vẫn ẩn.
        assert DOC in found and GSM_CHILD in found and "fake-doc-gsm-quy-dinh-tram-sac" in found
        assert not call("drive_read", {"file_id": GSM_CHILD})[0].is_error
        assert call("drive_read", {"file_id": "fake-md-huong-dan-wifi"})[0].is_error
        created = running.workspace.data.create_file("Ghi chú (tổng hợp)", "text/plain", "text/plain", b"x", None)
        assert call("drive_read", {"file_id": created["file_id"]})[0].is_error  # người khác tạo: không thấy
        view = running.workspace.backend(running.workspace.manager.access(ORG, None, None), ORG, None)
        mine = view.create_file("Báo cáo của cAI (tổng hợp)", "text/plain", "text/plain", b"ok", None)
        assert not call("drive_read", {"file_id": mine["file_id"]})[0].is_error
        with pytest.raises(server.BackendError):
            view.create_file("Ngoài phạm vi", "text/plain", "text/plain", b"x", "fake-folder-phong-ban")
    finally:
        running.stop()


def test_real_mode_page_loads_google_picker_with_nonce_csp_and_no_server_token():
    keys = picker.PickerKeys("AIza" + "x" * 35, "123456789012")
    pending = kit_accounts.PendingLogin("google", ORG, None, "v", "google-workspace", "a" * 16, "agent@example.test",
                                        None, purpose=picker.PURPOSE)
    response = picker.real_page("state-1", pending, keys, "client-1.apps.googleusercontent.com")
    text = response.body.decode()
    csp = response.headers["content-security-policy"]
    nonce = csp.split("'nonce-")[1].split("'")[0]
    assert text.count(f'nonce="{nonce}"') == 4 and "'unsafe-inline'" not in csp.split("style-src")[0]
    assert response.headers["x-frame-options"] == "DENY"
    config = json.loads(text.split('type="application/json"')[1].split(">", 1)[1].split("</script>")[0])
    assert config == {"state": "state-1", "pickedPath": picker.PICKED_PATH, "apiKey": keys.api_key, "appId": "123456789012",
                      "clientId": "client-1.apps.googleusercontent.com", "scope": picker.DRIVE_FILE_SCOPE,
                      "loginHint": "agent@example.test", "locale": "vi", "maxItems": picker.MAX_PER_PICK}
    # Nhãn tài khoản không thoát khỏi JSON của thẻ script.
    hostile = pending._replace(expected_label="</script><script>alert(1)</script>")
    assert "</script><script>alert(1)" not in picker.real_page("s", hostile, keys, "c").body.decode()


def test_real_mode_without_keys_refuses_and_with_keys_serves_the_google_page(monkeypatch, tmp_path):
    fake = server.FakeWorkspace()
    for keys, status in ((None, 409), (picker.PickerKeys("AIza" + "y" * 35, "42"), 200)):
        workspace = server.KitWorkspace(fake.manager, fake.client, profile="picked", picker=keys)
        running = server.start_in_thread(workspace, return_url=RETURN_URL)
        try:
            fake.set_origin(running.origin)
            started = httpx2.post(f"{running.origin}/admin/oauth/start", json={}, headers=auth(running)).json()
            callback = httpx2.get(f"{running.origin}/oauth/callback",
                                  params={"state": state_of(started["authorization_url"]), "code": fake.code_for()})
            assert callback.status_code == 303
            response = httpx2.post(f"{running.origin}{picker.START_PATH}", json={"account_id": account_of(running)},
                                   headers=auth(running))
            assert response.status_code == status, response.text
            if keys is None:
                assert response.json()["error"]["code"] == "picker_not_configured"
                continue
            page = httpx2.get(response.json()["picker_url"])
            assert page.status_code == 200 and "https://apis.google.com/js/api.js" in page.text
            assert '"clientId": "fake-client"' in page.text and running.token not in page.text
        finally:
            running.stop()
            fake.manager.forget_org(ORG)


def test_picker_keys_and_default_profile_from_env(monkeypatch):
    monkeypatch.delenv(picker.API_KEY_ENV, raising=False)
    monkeypatch.delenv(picker.APP_ID_ENV, raising=False)
    monkeypatch.delenv(google_accounts.SCOPE_PROFILE_ENV, raising=False)
    assert picker.keys_from_env() is None
    assert google_accounts.scope_profile() == "full"
    assert google_accounts.scope_profile(picker=True) == "picked"
    monkeypatch.setenv(google_accounts.SCOPE_PROFILE_ENV, "full")
    assert google_accounts.scope_profile(picker=True) == "full"  # đặt rõ thì theo biến
    monkeypatch.setenv(picker.API_KEY_ENV, "AIza" + "z" * 35)
    with pytest.raises(SystemExit, match=picker.APP_ID_ENV):
        picker.keys_from_env()
    monkeypatch.setenv(picker.APP_ID_ENV, "12ab")
    with pytest.raises(SystemExit):
        picker.keys_from_env()
    monkeypatch.setenv(picker.APP_ID_ENV, "123456789012")
    assert picker.keys_from_env() == picker.PickerKeys("AIza" + "z" * 35, "123456789012")


def test_personal_connections_read_the_whole_drive_while_the_org_sees_picked_files(monkeypatch, tmp_path):
    """Spec 175 §7: kết nối của tổ chức ở hồ sơ `picked`, kết nối cá nhân xin `full` (drive.readonly) nên thấy mọi file
    của người đó mà không cần chọn; tool tên thường theo header chế độ (`X-Cai-Account-Mode`)."""
    monkeypatch.delenv(google_accounts.SCOPE_PROFILE_ENV, raising=False)
    assert google_accounts.personal_scope_profile() == "full"
    assert google_accounts.personal_scope_profile("picked") == "picked"  # người vận hành ép `picked` cho mọi kết nối
    running = server.start_in_thread(server.FakeWorkspace(profile="picked", personal_profile="full"),
                                     return_url=RETURN_URL)
    use_directory(monkeypatch, tmp_path, {"google-workspace": running.url})
    try:
        link_fake_account(running, ORG)
        link_fake_account(running, ORG, subject="user-a", hint="google-personal")
        org_scopes = httpx2.get(f"{running.origin}/admin/accounts", headers=auth(running)).json()["accounts"][0]["scopes"]
        mine = httpx2.get(f"{running.origin}/admin/accounts", params={"subject": "user-a"},
                          headers=auth(running)).json()["accounts"][0]["scopes"]
        assert google_accounts.DRIVE_READONLY in mine and google_accounts.DRIVE_READONLY not in org_scopes
        assert call("drive_search", {"query": "quy", "max_results": 10})[1]["files"] == []
        params = McpParams(server_ref="directory:google-workspace", remote_tool="drive_read", risk_tier="RX",
                           auth_ref=f"env:{GOOGLE_TOKEN_ENV}")
        target = resolve_server(params, environment="test", org_id=ORG, subject_id="user-a", account_mode="personal")
        result = call_tool(target, SETTINGS, "drive_read", {"file_id": DOC})
        assert not result.is_error
    finally:
        running.stop()
