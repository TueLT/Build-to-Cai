"""Chuẩn connector (Spec 130): kho token, nhiều tài khoản, sức khỏe, backoff, chống ghi trùng, cassette, giao thức quản
trị, smoke harness — trên một connector đồ chơi (simulator) dựng bằng `tools/connector_kit`. Không gọi mạng ngoài.
"""

import urllib.parse
from pathlib import Path
from typing import Annotated

import boto3
import httpx2
import pytest
from moto import mock_aws
from mcp.server.mcpserver import Context
from pydantic import Field

from tests.connector_support import admin_headers, connect, mcp_call, redirect_query
from tests.notes_connector import PRODUCT, NotesApi, build

from connector_kit import errors  # noqa: E402 — sys.path do connector_support thêm
from connector_kit.accounts import AccountManager, ProductConfig, StateSealer, account_health
from connector_kit.app import PUBLISH, READ_ONLY, AccountArg, ConnectorApp, ThreadedServer
from connector_kit.cassette import CassetteMismatch, CassetteTransport, RecordingTransport
from connector_kit.errors import ConnectorError
from connector_kit.http import HttpRequest, HttpResponse, ProviderClient, RateSignal, TransportError
from connector_kit.ledger import MemoryLedger
from connector_kit.oauth2 import OAuth2Config, StandardOAuth2Provider
from connector_kit.simulator import Fault, SimConsent, SimIdentity, SimResponse, SimulatedApi, route
from connector_kit.smoke import SmokePlan, SmokeStep, mcp_caller, run_plan
from connector_kit.vault import FileVault, MemoryVault, SecretsManagerVault

ORG = "org-kit-a"
OTHER_ORG = "org-kit-b"


@pytest.fixture
def notes():
    api = NotesApi()
    running, manager, client = build(api)
    yield running, manager, api, client
    running.stop()


def accounts(running, org=ORG, subject=None):
    params = {"subject": subject} if subject else {}
    response = httpx2.get(f"{running.origin}/admin/accounts", params=params, headers=admin_headers(running, org))
    assert response.status_code == 200, response.text
    return response.json()["accounts"]


# --- Luồng kết nối, nhiều tài khoản ---


def test_connect_two_accounts_default_and_account_argument(notes):
    running, manager, api, _ = notes
    first = redirect_query(connect(running, ORG, "notes"))
    assert first["oauth"] == "connected" and first["connector"] == "notes"
    second = redirect_query(connect(running, ORG, "notes", identity="marketing@"))
    listed = accounts(running)
    assert [item["label"] for item in listed] == ["chu-shop@example.test", "marketing@example.test"]
    assert [item["default"] for item in listed] == [True, False]
    assert {item["account_id"] for item in listed} == {first["account"], second["account"]}
    assert all(item["health"]["state"] == "ok" for item in listed)

    is_error, body = mcp_call(running, ORG, "notes_list", {})
    assert not is_error and body["notes"][0]["text"] == "Khuyến mãi tháng 10"
    assert body["account"]["label"] == "chu-shop@example.test"
    is_error, body = mcp_call(running, ORG, "notes_list", {"account": "MARKETING@example.test"})
    assert not is_error and body["notes"] == [] and body["account"]["account_id"] == second["account"]
    is_error, body = mcp_call(running, ORG, "notes_list", {"account": "nobody@example.test"})
    assert is_error and body["error"]["code"] == errors.ACCOUNT_NOT_FOUND
    assert len(body["error"]["details"]["accounts"]) == 2

    switched = httpx2.post(f"{running.origin}/admin/accounts/default", json={"account_id": second["account"]},
                           headers=admin_headers(running, ORG))
    assert switched.status_code == 200
    _, body = mcp_call(running, ORG, "notes_list", {})
    assert body["account"]["account_id"] == second["account"]
    status = httpx2.get(f"{running.origin}/admin/oauth/status", headers=admin_headers(running, ORG)).json()
    assert status["status"] == "connected" and status["accounts"] == 2 and status["email"] == "marketing@example.test"

    is_error, body = mcp_call(running, ORG, "notes_list_accounts", {})
    assert not is_error and [item["default"] for item in body["accounts"]] == [False, True]


def test_orgs_are_isolated_and_reconnect_same_identity_updates_account(notes):
    running, _, api, _ = notes
    connect(running, ORG, "notes")
    is_error, body = mcp_call(running, OTHER_ORG, "notes_list", {})
    assert is_error and body["error"]["code"] == errors.NOT_CONNECTED
    connect(running, ORG, "notes")
    assert len(accounts(running)) == 1
    # Kết nối lại cùng danh tính thu hồi credential cũ (Google/TikTok thu hồi theo token).
    assert len(api.revoked_tokens) == 1


def test_denied_consent_and_invalid_state(notes):
    running, *_ = notes
    assert redirect_query(connect(running, ORG, "notes", deny=True))["oauth"] == "denied"
    bad = httpx2.get(f"{running.origin}/oauth/callback", params={"state": "forged", "code": "x"})
    assert bad.status_code == 400
    assert accounts(running) == []


def test_state_is_single_use(notes):
    running, *_ = notes
    started = httpx2.post(f"{running.origin}/admin/oauth/start", json={"return_hint": "notes"},
                          headers=admin_headers(running, ORG)).json()["authorization_url"]
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(started).query)["state"][0]
    page = httpx2.get(started)
    href = page.text.split('href="', 1)[1].split('"', 1)[0].replace("&amp;", "&")
    assert httpx2.get(running.origin + href, follow_redirects=False).status_code == 303
    replay = httpx2.get(f"{running.origin}/oauth/callback", params={"state": state, "code": "simcode-x"})
    assert replay.status_code == 400


def test_too_many_accounts_rejected(notes):
    running, manager, api, _ = notes
    api.identities["u3"] = SimIdentity("u3", "ba@example.test", "1003")
    api.identities["u4"] = SimIdentity("u4", "bon@example.test", "1004")
    for name in ("chu-shop", "marketing", "ba@"):
        connect(running, ORG, "notes", identity=name)
    query = redirect_query(connect(running, ORG, "notes", identity="bon@"))
    assert query["oauth"] == "error" and query["reason"] == "too_many_accounts"
    assert len(accounts(running)) == 3


# --- Sức khỏe: thu hồi, thiếu scope, kết nối lại đúng tài khoản ---


def test_revoked_access_marks_reauth_and_reconnect_restores(notes):
    running, manager, api, _ = notes
    account = redirect_query(connect(running, ORG, "notes"))["account"]
    manager._access.clear()  # noqa: SLF001 — buộc làm mới ở lời gọi sau
    api.expire("u1")
    is_error, body = mcp_call(running, ORG, "notes_list", {})
    assert is_error and body["error"]["code"] == errors.REAUTH_REQUIRED
    view = accounts(running)[0]
    assert view["status"] == "reauth_required" and view["health"] == {
        "state": "reauth_required", "problems": ["reauth_required"], "action": "reconnect"}
    api.restore("u1")
    # Kết nối lại bằng tài khoản khác → từ chối, tài khoản cũ giữ nguyên.
    wrong = redirect_query(connect(running, ORG, "notes", account_id=account, identity="marketing@"))
    assert wrong["reason"] == "account_mismatch"
    assert len(accounts(running)) == 1
    fixed = redirect_query(connect(running, ORG, "notes", account_id=account, identity="chu-shop"))
    assert fixed["oauth"] == "connected" and fixed["account"] == account
    assert accounts(running)[0]["health"]["state"] == "ok"
    assert not mcp_call(running, ORG, "notes_list", {})[0]


def test_read_only_grant_blocks_writes_and_suggests_grant_write(notes):
    running, *_ = notes
    connect(running, ORG, "notes", read_only=True)
    view = accounts(running)[0]
    assert view["write_access"] is False and view["health"]["action"] == "grant_write"
    assert not mcp_call(running, ORG, "notes_list", {})[0]
    is_error, body = mcp_call(running, ORG, "notes_create", {"text": "x"}, idempotency_key="k1")
    assert is_error and body["error"]["code"] == errors.INSUFFICIENT_SCOPE


def test_account_health_states():
    now = 1_000_000.0
    record = {"status": "connected", "scopes": ["notes.read", "notes.write"]}
    assert account_health(record, PRODUCT, now)["state"] == "ok"
    assert account_health(record | {"refresh_expires_at": now + 86400}, PRODUCT, now)["state"] == "expiring"
    assert account_health(record | {"refresh_expires_at": now - 1}, PRODUCT, now)["state"] == "reauth_required"
    assert account_health(record | {"scopes": []}, PRODUCT, now)["state"] == "missing_scopes"
    limited = account_health(record | {"rate_limited_until": now + 30}, PRODUCT, now)
    assert limited["state"] == "rate_limited" and limited["action"] is None
    degraded = account_health(record | {"last_ok_at": now - 100, "last_error_at": now - 10}, PRODUCT, now)
    assert degraded["state"] == "degraded"


# --- Ghi: chống trùng, kết quả không rõ, backoff ---


def test_write_idempotency_replays_without_second_call(notes):
    running, _, api, _ = notes
    connect(running, ORG, "notes")
    first = mcp_call(running, ORG, "notes_create", {"text": "Bài mới"}, idempotency_key="effect-1")
    again = mcp_call(running, ORG, "notes_create", {"text": "Bài mới"}, idempotency_key="effect-1")
    assert not first[0] and not again[0] and again[1]["replayed"] is True
    assert again[1]["note"] == first[1]["note"]
    assert [note["text"] for note in api.notes["u1"]].count("Bài mới") == 1
    conflict = mcp_call(running, ORG, "notes_create", {"text": "Khác"}, idempotency_key="effect-1")
    assert conflict[0] and conflict[1]["error"]["code"] == errors.IDEMPOTENCY_CONFLICT


def test_write_timeout_after_send_is_outcome_unknown_and_never_resent(notes):
    running, _, api, _ = notes
    connect(running, ORG, "notes")
    api.inject(Fault("timeout_after_send", path_contains="/v1/notes", method="POST"))
    is_error, body = mcp_call(running, ORG, "notes_create", {"text": "Bài A"}, idempotency_key="effect-2")
    assert is_error and body["error"]["code"] == errors.OUTCOME_UNKNOWN
    is_error, body = mcp_call(running, ORG, "notes_create", {"text": "Bài A"}, idempotency_key="effect-2")
    assert is_error and body["error"]["code"] == errors.OUTCOME_UNKNOWN
    posts = [item for item in api.requests if item["method"] == "POST" and item["url"].endswith("/v1/notes")]
    assert len(posts) == 1
    assert accounts(running)[0]["health"]["state"] == "degraded"


def test_write_rejected_by_rate_limit_is_retried(notes):
    running, _, api, _ = notes
    connect(running, ORG, "notes")
    api.inject(Fault("rate_limit", path_contains="/v1/notes", method="POST", retry_after=1))
    is_error, body = mcp_call(running, ORG, "notes_create", {"text": "Bài B"}, idempotency_key="effect-3")
    assert not is_error and body["note"]["text"] == "Bài B"


def test_read_rate_limit_backoff_then_rate_limited_error(notes):
    running, _, api, _ = notes
    connect(running, ORG, "notes")
    api.inject(Fault("server_error", path_contains="/v1/notes", count=2))
    assert not mcp_call(running, ORG, "notes_list", {})[0]
    api.inject(Fault("rate_limit", path_contains="/v1/notes", retry_after=3600))
    is_error, body = mcp_call(running, ORG, "notes_list", {})
    assert is_error and body["error"]["code"] == errors.RATE_LIMITED and body["error"]["retry_after"] == 3600
    assert accounts(running)[0]["health"]["state"] == "rate_limited"


def _client(responses, **kwargs):
    calls = []

    def transport(request, timeout):
        calls.append(request)
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    delays = []
    client = ProviderClient(transport, sleep=delays.append, jitter=lambda: 1.0, **kwargs)
    return client, calls, delays


def test_client_retry_policy():
    ok = HttpResponse(200, {}, b"{}")
    client, calls, delays = _client([HttpResponse(503, {}, b""), TransportError(True, "timeout"), ok])
    assert client.send(HttpRequest("GET", "https://x.test/a")).status == 200 and len(calls) == 3
    assert delays == [0.5, 1.0]

    client, calls, _ = _client([HttpResponse(503, {}, b"")])
    with pytest.raises(ConnectorError) as raised:
        client.send(HttpRequest("POST", "https://x.test/a", write=True))
    assert raised.value.code == errors.OUTCOME_UNKNOWN and len(calls) == 1

    client, calls, _ = _client([HttpResponse(503, {}, b""), ok])
    assert client.send(HttpRequest("POST", "https://x.test/a", write=True, retry_safe=True)).status == 200

    client, calls, delays = _client([TransportError(False, "ConnectionRefusedError"),
                                     HttpResponse(429, {"retry-after": "2"}, b""), ok])
    assert client.send(HttpRequest("POST", "https://x.test/a", write=True)).status == 200
    assert delays == [0.5, 2.0]

    client, _, _ = _client([HttpResponse(200, {}, b'{"error": {"code": 4}}'), ok],
                           rate_limited=lambda response: RateSignal(b'"code": 4' in response.body, 1.0))
    assert client.send(HttpRequest("GET", "https://x.test/a")).body == b"{}"

    client, _, _ = _client([HttpResponse(503, {}, b"")] * 4)
    with pytest.raises(ConnectorError) as raised:
        client.send(HttpRequest("GET", "https://x.test/a"))
    assert raised.value.code == errors.PROVIDER_UNAVAILABLE


# --- Giao thức quản trị: bearer, ngắt kết nối, xóa dữ liệu org ---


def test_admin_requires_bearer_and_valid_headers(notes):
    running, *_ = notes
    assert httpx2.get(f"{running.origin}/admin/accounts", headers={"X-Cai-Org-Id": ORG}).status_code == 401
    bad = httpx2.get(f"{running.origin}/admin/accounts", headers=admin_headers(running, "Org Bad!"))
    assert bad.status_code == 400
    assert httpx2.get(f"{running.origin}/healthz").json() == {"status": "ok"}
    # Callback theo slug là đường công khai (nhà cung cấp chuyển trình duyệt về, không có bearer).
    assert httpx2.get(f"{running.origin}/oauth/notes/callback", params={"state": "x", "code": "y"}).status_code == 400
    unknown = httpx2.get(f"{running.origin}/admin/accounts", headers=admin_headers(running, ORG, "other-connector"))
    assert unknown.status_code == 400 and unknown.json()["error"]["code"] == "unknown_connector"


def test_disconnect_one_account_then_forget_org(notes):
    running, _, api, _ = notes
    first = redirect_query(connect(running, ORG, "notes"))["account"]
    connect(running, ORG, "notes", identity="marketing@")
    connect(running, ORG, "notes", subject="user-lan")
    removed = httpx2.post(f"{running.origin}/admin/oauth/disconnect", json={"account_id": first},
                          headers=admin_headers(running, ORG)).json()
    assert removed["removed"] == 1 and removed["revoked"] is True
    remaining = accounts(running)
    assert [item["label"] for item in remaining] == ["marketing@example.test"] and remaining[0]["default"] is True
    subjects = httpx2.get(f"{running.origin}/admin/oauth/subjects", headers=admin_headers(running, ORG)).json()
    assert [item["subject"] for item in subjects["subjects"]] == ["user-lan"]
    forgotten = httpx2.post(f"{running.origin}/admin/oauth/forget-org", headers=admin_headers(running, ORG)).json()
    assert forgotten == {"removed": 2, "revoked": 2}
    assert accounts(running) == [] and accounts(running, subject="user-lan") == []


def test_preview_tool_and_personal_accounts(notes):
    running, *_ = notes
    connect(running, ORG, "notes", subject="user-lan")
    is_error, body = mcp_call(running, ORG, "notes_preview_write", {"tool": "notes_create",
                                                                     "args": '{"text": "Xin chào"}'})
    assert is_error and body["error"]["code"] == errors.NOT_CONNECTED  # tool org không dùng tài khoản cá nhân
    connect(running, ORG, "notes")
    is_error, body = mcp_call(running, ORG, "notes_preview_write", {"tool": "notes_create",
                                                                     "args": '{"text": "Xin chào"}'})
    assert not is_error and body["after"] == {"text": "Xin chào"} and body["visibility"] == "public"


def test_smoke_plan_against_fake(notes):
    running, *_ = notes
    connect(running, ORG, "notes")

    def read(context):
        context.values["count"] = len(context.call("notes_list", {})["notes"])

    def write(context):
        context.call("notes_create", {"text": "smoke"}, write=True)

    plan = SmokePlan("notes", (SmokeStep("read notes", read), SmokeStep("create note", write, write=True)))
    report = run_plan(plan, mcp_caller(running.url, admin_headers(running, ORG)))
    assert report["status"] == "green" and [step["status"] for step in report["steps"]] == ["ok", "ok"]
    broken = run_plan(plan, mcp_caller(running.url, admin_headers(running, OTHER_ORG)))
    assert broken["status"] == "red" and broken["steps"][0]["code"] == errors.NOT_CONNECTED


# --- Kho token ---


def test_file_vault_encrypts_and_rejects_wrong_key(tmp_path):
    from cryptography.fernet import Fernet

    key = Fernet.generate_key().decode()
    path = tmp_path / "tokens.enc"
    vault = FileVault(path, key)
    vault.put("notes/org-a/a/0123456789abcdef", {"credentials": {"refresh_token": "very-secret"}})
    assert b"very-secret" not in path.read_bytes()
    assert FileVault(path, key).get("notes/org-a/a/0123456789abcdef")["credentials"]["refresh_token"] == "very-secret"
    assert FileVault(path, key).keys("notes/org-a/") == ("notes/org-a/a/0123456789abcdef",)
    with pytest.raises(errors.OAuthFlowError):
        FileVault(path, Fernet.generate_key().decode())
    with pytest.raises(ValueError):
        vault.put("../escape", {})


def test_vault_from_env_postgres_needs_database_and_key(monkeypatch, tmp_path):
    from connector_kit.vault import vault_from_env
    from cryptography.fernet import Fernet

    monkeypatch.setenv("CAI_CONNECTOR_VAULT", "postgres")
    monkeypatch.delenv("CAI_CONNECTOR_VAULT_DSN", raising=False)
    monkeypatch.delenv("CAI_CONNECTOR_LEDGER_DSN", raising=False)
    monkeypatch.setenv("NOTES_STORE_KEY", Fernet.generate_key().decode())
    options = {"file_env": "NOTES_FILE", "key_env": "NOTES_STORE_KEY", "default_file": tmp_path / "x.enc",
               "repo_root": tmp_path}
    with pytest.raises(SystemExit, match="CAI_CONNECTOR_LEDGER_DSN"):
        vault_from_env("notes", **options)
    monkeypatch.setenv("CAI_CONNECTOR_LEDGER_DSN", "postgresql://u:p@127.0.0.1:1/x")
    monkeypatch.delenv("NOTES_STORE_KEY")
    with pytest.raises(SystemExit, match="NOTES_STORE_KEY"):
        vault_from_env("notes", **options)


@mock_aws
def test_secrets_manager_vault_one_secret_per_account():
    client = boto3.client("secretsmanager", region_name="ap-southeast-1")
    now = [0.0]
    vault = SecretsManagerVault(client, prefix="cai/staging/connectors/", namespace="notes", clock=lambda: now[0])
    key = "notes/org-a/a/0123456789abcdef"
    assert vault.get(key) is None
    vault.put(key, {"label": "a@example.test", "credentials": {"refresh_token": "r1"}})
    vault.put("notes/org-a/u/user-1/a/fedcba9876543210", {"label": "b"})
    vault.put("notes/org-ab/a/0000000000000000", {"label": "c"})
    names = sorted(item["Name"] for item in client.list_secrets()["SecretList"])
    assert names[0] == "cai/staging/connectors/notes/notes/org-a/a/0123456789abcdef"
    tags = client.describe_secret(SecretId=names[0])["Tags"]
    assert {"Key": "cai:namespace", "Value": "notes"} in tags
    assert vault.keys("notes/org-a/") == ("notes/org-a/a/0123456789abcdef", "notes/org-a/u/user-1/a/fedcba9876543210")
    vault.put(key, {"label": "a2"})
    now[0] = 100.0
    fresh = SecretsManagerVault(client, prefix="cai/staging/connectors/", namespace="notes")
    assert fresh.get(key) == {"label": "a2"}
    vault.delete(key)
    assert vault.get(key) is None and fresh.keys("notes/org-a/a/") == ()
    vault.delete(key)  # xóa lần hai không lỗi


@mock_aws
def test_accounts_on_secrets_manager_vault():
    api = NotesApi()
    vault = SecretsManagerVault(boto3.client("secretsmanager", region_name="ap-southeast-1"),
                                prefix="cai/test/connectors/", namespace="notes")
    running, manager, _ = build(api, vault=vault)
    try:
        connect(running, ORG, "notes")
        assert not mcp_call(running, ORG, "notes_list", {})[0]
        assert len(accounts(running)) == 1
    finally:
        running.stop()


# --- Cassette ---


def test_cassette_matching_and_recording(tmp_path: Path):
    cassette = {"interactions": [
        {"request": {"method": "GET", "url": "https://graph.test/v1/me", "query": {"fields": "id"}},
         "response": {"status": 200, "json": {"id": "1"}}},
        {"request": {"method": "POST", "url": "https://graph.test/v1/feed", "form": {"message": "hi"}},
         "response": {"status": 200, "json": {"id": "p1"}}},
    ]}
    transport = CassetteTransport(cassette)
    response = transport(HttpRequest("GET", "https://graph.test/v1/me?fields=id&access_token=t"), 5)
    assert response.json() == {"id": "1"}
    with pytest.raises(CassetteMismatch):
        transport.assert_exhausted()
    with pytest.raises(CassetteMismatch) as mismatch:
        transport(HttpRequest("GET", "https://graph.test/v1/me?fields=name&access_token=secret-token"), 5)
    assert "secret-token" not in str(mismatch.value)
    transport(HttpRequest("POST", "https://graph.test/v1/feed",
                          {"Content-Type": "application/x-www-form-urlencoded"}, b"message=hi&access_token=t"), 5)
    transport.assert_exhausted()
    assert transport.calls[-1]["form"]["access_token"] == "<redacted>"

    replay = CassetteTransport({"interactions": [{"request": {"url": "https://graph.test/v1/token"}, "response": {
        "json": {"access_token": "live-token", "id": "9"}, "headers": {"x-app-usage": "{}"}}}]})
    recorder = RecordingTransport(replay, source="ghi thử")
    recorder(HttpRequest("GET", "https://graph.test/v1/token?client_secret=abc"), 5)
    out = tmp_path / "cassette.json"
    recorder.save(out)
    text = out.read_text(encoding="utf-8")
    assert "live-token" not in text and "abc" not in text and "<redacted>" in text
    # Cassette vừa ghi phát lại được: `<redacted>` khớp mọi giá trị của khóa; form thu hồi (`token`) cũng bị lọc.
    again = CassetteTransport(out)
    assert again(HttpRequest("GET", "https://graph.test/v1/token?client_secret=other"), 5).json()["id"] == "9"
    with pytest.raises(CassetteMismatch):
        CassetteTransport(out)(HttpRequest("GET", "https://graph.test/v1/token"), 5)
    revoke = RecordingTransport(CassetteTransport({"interactions": [{"request": {"method": "POST", "url": "https://graph.test/revoke"},
                                                                     "response": {"json": {}}}]}), source="thu hồi")
    revoke(HttpRequest("POST", "https://graph.test/revoke", {"Content-Type": "application/x-www-form-urlencoded"},
                       b"token=refresh-secret"), 5)
    assert revoke.interactions[0]["request"]["form"] == {"token": "<redacted>"}


def test_memory_ledger_states():
    ledger = MemoryLedger()
    calls = []

    def write():
        calls.append(1)
        return {"id": "x"}

    assert ledger.run(("p", "k", "e1"), "d1", write) == ({"id": "x"}, False)
    assert ledger.run(("p", "k", "e1"), "d1", write) == ({"id": "x"}, True)
    assert len(calls) == 1
    with pytest.raises(ConnectorError) as raised:
        ledger.run(("p", "k", "e1"), "d2", write)
    assert raised.value.code == errors.IDEMPOTENCY_CONFLICT

    def failing():
        raise ConnectorError(errors.INVALID_ARGUMENT, "sai")

    with pytest.raises(ConnectorError):
        ledger.run(("p", "k", "e2"), "d1", failing)
    assert ledger.run(("p", "k", "e2"), "d1", write)[1] is False  # thất bại chắc chắn → chạy lại được

    def unknown():
        raise ConnectorError(errors.OUTCOME_UNKNOWN, "?")

    with pytest.raises(ConnectorError):
        ledger.run(("p", "k", "e3"), "d1", unknown)
    with pytest.raises(ConnectorError) as raised:
        ledger.run(("p", "k", "e3"), "d1", write)
    assert raised.value.code == errors.OUTCOME_UNKNOWN


def test_state_sealer_expiry_and_tamper():
    now = [1000.0]
    sealer = StateSealer(clock=lambda: now[0])
    from connector_kit.accounts import PendingLogin

    state = sealer.seal(PendingLogin("notes", ORG, None, "verifier", "notes"))
    assert sealer.peek(state).org_id == ORG
    assert sealer.peek(state).purpose == "login"
    assert sealer.consume(state[:-2] + "xx") is None
    # Việc khác của server (Spec 131 §5: Picker) đi cùng state và giữ nguyên khi mở.
    other = sealer.seal(PendingLogin("notes", ORG, None, "v", None, "a" * 16, "x@example.test", None, purpose="picker"))
    assert (sealer.peek(other).purpose, sealer.peek(other).account_id, sealer.ttl_seconds) == ("picker", "a" * 16, 600)
    now[0] += 601
    assert sealer.consume(state) is None


# --- Cấu hình chạy thật ---


def test_production_runtime_guard_and_bind_host(monkeypatch):
    from connector_kit.app import check_bind_host, check_runtime
    from cryptography.fernet import Fernet

    monkeypatch.setenv("CAI_ENV", "production")
    monkeypatch.delenv("CAI_CONNECTOR_VAULT", raising=False)
    monkeypatch.delenv("CAI_CONNECTOR_STATE_KEY", raising=False)
    with pytest.raises(SystemExit) as raised:
        check_runtime(fake=True)
    assert "fake" in str(raised.value) and "aws" in str(raised.value) and "CAI_CONNECTOR_STATE_KEY" in str(raised.value)
    monkeypatch.setenv("CAI_CONNECTOR_VAULT", "aws")
    monkeypatch.setenv("CAI_CONNECTOR_STATE_KEY", Fernet.generate_key().decode())
    check_runtime(fake=False)
    monkeypatch.setenv("CAI_CONNECTOR_VAULT", "postgres")  # deployment không có AWS (Spec 105)
    check_runtime(fake=False)
    monkeypatch.setenv("CAI_CONNECTOR_VAULT", "file")
    with pytest.raises(SystemExit):
        check_runtime(fake=False)
    monkeypatch.setenv("CAI_ENV", "local")
    monkeypatch.setenv("CAI_CONNECTOR_VAULT", "file")
    check_runtime(fake=True)

    monkeypatch.delenv("CAI_MCP_ALLOWED_HOSTS", raising=False)
    with pytest.raises(SystemExit):
        check_bind_host("0.0.0.0")
    check_bind_host("127.0.0.1")
    monkeypatch.setenv("CAI_MCP_ALLOWED_HOSTS", "mcp-notes:8770")
    check_bind_host("0.0.0.0")


def test_allowed_hosts_enable_dns_rebinding_protection(monkeypatch):
    monkeypatch.setenv("CAI_MCP_ALLOWED_HOSTS", "mcp-notes:8770")
    running, *_ = build(NotesApi())
    try:
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        headers = admin_headers(running, ORG) | {"Accept": "application/json, text/event-stream"}
        wrong = httpx2.post(running.url, json=body, headers=headers)
        assert wrong.status_code in (400, 421)
        right = httpx2.post(running.url, json=body, headers=headers | {"Host": "mcp-notes:8770"})
        assert right.status_code == 200, right.text
        assert httpx2.get(f"{running.origin}/healthz").status_code == 200
    finally:
        running.stop()
