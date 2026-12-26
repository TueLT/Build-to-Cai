"""Khóa API riêng của org (BYOK, Spec 121, C3) trên PostgreSQL + HTTP thật: chỉ admin của org gốc quản trị; khóa được
kiểm với provider trước khi lưu (validator giả, không gọi mạng), lưu mã hóa phong bì, API chỉ trả 4 ký tự cuối; space
dùng khóa của org gốc; worker giải mã đúng khóa của org, khóa hỏng thì provider tắt cho org; ô chọn model đánh dấu model
org chưa gọi được."""

import base64
import os
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from agents.registry import ModelBinding
from harness.coordination.runner import org_router
from harness.runtime.providers import ProviderRouter
from persistence.provider_keys import ProviderKeyring, mark_invalid
from persistence.schema import audit_events, org_provider_keys
from task_services import provider_keys as service
from test_spaces import ADMIN, TEACHER_A, h, root, two_spaces  # noqa: F401
from governance.crypto import envelope_from_env

pytestmark = pytest.mark.goal("C3")

URL = "/api/v1/settings/provider-keys"
GOOD = "sk-ant-fixture-good-key-7f3a"
OTHER = "sk-ant-fixture-good-key-91bc"
OPENAI_GOOD = "sk-fixture-good-openai-key-55d0"


@pytest.fixture
def byok(root, monkeypatch):
    monkeypatch.setenv("CAI_LOCAL_ENVELOPE_KEY", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.delenv("CAI_KMS_KEY_ID", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    checked: list[tuple[str, str]] = []

    def validator(provider, api_key):
        checked.append((provider, api_key))
        if "bad" in api_key:
            raise service.KeyRejected("AuthenticationError (HTTP 401)")
        if "flaky" in api_key:
            raise service.KeyUnverified("APIConnectionError")

    monkeypatch.setattr(service, "validate_with_provider", validator)
    client, org = root
    return client, org, checked


def items(response):
    assert response.status_code == 200, response.text
    return {item["provider"]: item for item in response.json()["items"]}


def test_only_the_root_admin_manages_keys_and_the_key_is_never_returned(byok, engine):
    client, org, checked = byok
    assert client.get(URL, headers=h(TEACHER_A, org)).status_code == 403
    assert client.put(f"{URL}/anthropic", headers=h(TEACHER_A, org), json={"api_key": GOOD}).status_code == 403
    assert checked == []  # kiểm quyền trước khi gọi provider

    before = items(client.get(URL, headers=h(ADMIN, org)))
    assert (before["anthropic"]["status"], before["anthropic"]["platform_key"]) == ("not_configured", False)
    assert (before["openai"]["status"], before["openai"]["platform_key"]) == ("not_configured", False)

    saved = client.put(f"{URL}/anthropic", headers=h(ADMIN, org), json={"api_key": f"  {GOOD}\n"})
    view = items(saved)["anthropic"]
    assert (view["configured"], view["status"], view["last4"], view["updated_by"]) == (True, "active", "7f3a", ADMIN)
    assert GOOD not in saved.text and checked == [("anthropic", GOOD)]
    with engine.connect() as conn:
        row = conn.execute(select(org_provider_keys).where(org_provider_keys.c.org_id == org)).one()
        events = conn.execute(select(audit_events.c.event, audit_events.c.reason_code).where(
            audit_events.c.org_id == org, audit_events.c.event.like("org.provider_key.%"))).all()
    assert GOOD.encode() not in row.ciphertext and row.kms_key_id.startswith("local:")
    assert events == [("org.provider_key.saved", "anthropic:…7f3a")]
    assert GOOD not in client.get(URL, headers=h(ADMIN, org)).text


def test_rejected_unverified_and_malformed_keys_are_not_saved(byok, engine):
    client, org, _ = byok
    rejected = client.put(f"{URL}/anthropic", headers=h(ADMIN, org), json={"api_key": "sk-ant-fixture-bad-key-0000"})
    assert (rejected.status_code, rejected.json()["code"]) == (422, "provider_key_invalid")
    unverified = client.put(f"{URL}/anthropic", headers=h(ADMIN, org), json={"api_key": "sk-ant-fixture-flaky-0000"})
    assert (unverified.status_code, unverified.json()["code"], unverified.json()["retryable"]) == (
        502, "provider_key_unverified", True)
    malformed = client.put(f"{URL}/anthropic", headers=h(ADMIN, org), json={"api_key": "short key"})
    assert (malformed.status_code, malformed.json()["code"]) == (422, "provider_key_malformed")
    assert "short key" not in malformed.text
    assert client.put(f"{URL}/mistral", headers=h(ADMIN, org), json={"api_key": GOOD}).status_code == 422
    assert items(client.get(URL, headers=h(ADMIN, org)))["anthropic"]["status"] == "not_configured"
    with engine.connect() as conn:
        assert conn.execute(select(audit_events.c.reason_code).where(
            audit_events.c.org_id == org, audit_events.c.event == "org.provider_key.rejected")).scalars().all() == [
            "anthropic:…0000"]


def test_replace_replay_remove_and_check_budget(byok, monkeypatch):
    client, org, checked = byok
    key = h(ADMIN, org)
    items(client.put(f"{URL}/anthropic", headers=key, json={"api_key": GOOD}))
    replay = items(client.put(f"{URL}/anthropic", headers=key, json={"api_key": GOOD}))
    assert replay["anthropic"]["last4"] == "7f3a" and len(checked) == 1  # cùng Idempotency-Key: không kiểm lại
    assert client.put(f"{URL}/anthropic", headers=key, json={"api_key": OTHER}).status_code == 409
    assert items(client.put(f"{URL}/anthropic", headers=h(ADMIN, org), json={"api_key": OTHER}))["anthropic"][
        "last4"] == "91bc"

    removal = h(ADMIN, org)
    assert items(client.delete(f"{URL}/anthropic", headers=removal))["anthropic"]["status"] == "not_configured"
    assert client.delete(f"{URL}/anthropic", headers=removal).status_code == 200  # lặp lại an toàn
    assert client.delete(f"{URL}/anthropic", headers=h(ADMIN, org)).status_code == 404

    monkeypatch.setattr(service, "CHECKS_PER_HOUR", 2)
    limited = client.put(f"{URL}/openai", headers=h(ADMIN, org), json={"api_key": OPENAI_GOOD})
    assert (limited.status_code, limited.json()["code"]) == (429, "provider_key_rate_limited")


def test_without_an_envelope_key_the_save_fails_closed(byok, monkeypatch):
    client, org, checked = byok
    monkeypatch.delenv("CAI_LOCAL_ENVELOPE_KEY")
    response = client.put(f"{URL}/anthropic", headers=h(ADMIN, org), json={"api_key": GOOD})
    assert (response.status_code, response.json()["code"]) == (503, "provider_keys_unavailable")
    assert checked == []


def test_spaces_use_the_root_key_and_cannot_manage_their_own(byok, two_spaces, engine):  # noqa: F811
    client, org, _ = byok
    _, _, (space, _) = two_spaces
    denied = client.get(URL, headers=h(TEACHER_A, space["org_id"]))
    assert denied.status_code == 403 and "provider_keys_root_only" in denied.json()["message"]
    items(client.put(f"{URL}/anthropic", headers=h(ADMIN, org), json={"api_key": GOOD}))

    keyring = ProviderKeyring(engine, envelope_from_env)
    found = keyring.credentials(space["org_id"])
    assert set(found) == {"anthropic"}
    credential = found["anthropic"]
    assert credential.api_key == GOOD and credential.credential_id.startswith(f"byok:{org}:")
    assert credential.limiter_key == f"byok:{org}:anthropic" and GOOD not in repr(credential)

    router = org_router(ProviderRouter(openai=object(), key_factory=lambda provider, key: SimpleNamespace(key=key)),
                        keyring, space["org_id"])
    claude = ModelBinding(provider="anthropic", model="claude-sonnet-5-5")
    assert router.available(claude)
    assert router.circuit_key(claude) == f"anthropic/claude-sonnet-5-5@{credential.credential_id}"


def test_keyring_fails_closed_on_invalid_or_unreadable_keys_and_caches_briefly(byok, engine):
    client, org, _ = byok
    items(client.put(f"{URL}/anthropic", headers=h(ADMIN, org), json={"api_key": GOOD}))
    clock = SimpleNamespace(now=0.0)
    keyring = ProviderKeyring(engine, envelope_from_env, ttl=60, clock=lambda: clock.now)
    credential = keyring.credentials(org)["anthropic"]

    keyring.mark_invalid(org, credential, "AuthenticationError (HTTP 401)")
    assert keyring.credentials(org) == {"anthropic": None}  # provider tắt cho org, không dùng khóa deployment
    view = items(client.get(URL, headers=h(ADMIN, org)))["anthropic"]
    assert (view["status"], view["last_error"]) == ("invalid", "AuthenticationError (HTTP 401)")

    # Admin lưu khóa mới: lần đánh dấu muộn của khóa cũ không đè trạng thái khóa mới.
    items(client.put(f"{URL}/anthropic", headers=h(ADMIN, org), json={"api_key": OTHER}))
    with engine.begin() as conn:
        assert not mark_invalid(conn, org, "anthropic", credential.fingerprint, "late")
    assert keyring.credentials(org) == {"anthropic": None}  # còn trong cache
    clock.now = 61
    assert keyring.credentials(org)["anthropic"].api_key == OTHER

    other = ProviderKeyring(engine, lambda: service.envelope_from_env(
        {"CAI_LOCAL_ENVELOPE_KEY": base64.b64encode(os.urandom(32)).decode(), "CAI_ENV": "test"}))
    assert other.credentials(org) == {"anthropic": None}  # khóa chủ khác: không giải mã được, provider tắt


def test_model_pickers_mark_models_the_org_cannot_call(byok, engine):
    client, org, _ = byok
    with engine.connect() as conn:
        catalog = {"claude": {"provider": "anthropic"}, "luna": {"provider": "openai"},
                   "local": {"provider": "openai_compatible", "endpoint": "local"}}
        endpoints = {"local": {"base_url": "http://local", "api_key_env": "CAI_FIXTURE_LOCAL_KEY"}}
        assert service.unavailable_models(conn, org, catalog, endpoints, env={}) == {
            "claude": "provider_not_configured", "luna": "provider_not_configured",
            "local": "provider_not_configured"}
        assert service.unavailable_models(conn, org, catalog, endpoints,
                                          env={"ANTHROPIC_API_KEY": "x", "OPENAI_API_KEY": "x",
                                               "CAI_FIXTURE_LOCAL_KEY": "y"}) == {}
    items(client.put(f"{URL}/anthropic", headers=h(ADMIN, org), json={"api_key": GOOD}))
    with engine.connect() as conn:
        assert service.unavailable_models(conn, org, catalog, endpoints, env={}) == {
            "luna": "provider_not_configured", "local": "provider_not_configured"}
    with engine.begin() as conn:
        conn.execute(org_provider_keys.update().where(org_provider_keys.c.org_id == org).values(status="invalid"))
    with engine.connect() as conn:
        assert service.unavailable_models(conn, org, catalog, endpoints, env={"ANTHROPIC_API_KEY": "x"}) == {
            "claude": "provider_key_invalid", "luna": "provider_not_configured",
            "local": "provider_not_configured"}
