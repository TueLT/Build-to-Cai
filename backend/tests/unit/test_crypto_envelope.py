"""Mã hóa phong bì (Spec 121 §2, Spec 170 §4): khóa local và KMS (moto) — bản mã gắn với org + mục đích, hỏng là lỗi
rõ; dạng lưu JSON/nhị phân và tiện ích theo env cho máy tính của agent."""

import base64
import os

import boto3
import pytest
from moto import mock_aws

from governance import crypto
from governance.crypto import (
    CryptoError, CryptoUnavailable, KmsEnvelope, LocalEnvelope, Sealed, envelope_from_env,
)

pytestmark = pytest.mark.goal("C3")

SECRET = b"sk-ant-test-secret-value-0001"


def local() -> LocalEnvelope:
    return LocalEnvelope(os.urandom(32))


def test_local_envelope_round_trips_and_never_stores_the_plaintext():
    envelope = local()
    sealed = envelope.seal(SECRET, org_id="org-a", purpose="provider-key:anthropic")
    assert SECRET not in sealed.ciphertext and SECRET not in sealed.wrapped_key
    assert sealed.key_id.startswith("local:")
    assert envelope.open(sealed, org_id="org-a", purpose="provider-key:anthropic") == SECRET


def test_two_seals_of_the_same_secret_differ():
    envelope = local()
    first = envelope.seal(SECRET, org_id="org-a", purpose="p")
    second = envelope.seal(SECRET, org_id="org-a", purpose="p")
    assert first.ciphertext != second.ciphertext and first.wrapped_key != second.wrapped_key


@pytest.mark.parametrize("org_id, purpose", [("org-b", "provider-key:anthropic"), ("org-a", "provider-key:openai")])
def test_local_envelope_refuses_another_org_or_purpose(org_id, purpose):
    envelope = local()
    sealed = envelope.seal(SECRET, org_id="org-a", purpose="provider-key:anthropic")
    with pytest.raises(CryptoError):
        envelope.open(sealed, org_id=org_id, purpose=purpose)


def test_local_envelope_detects_tampering_and_a_different_master_key():
    envelope = local()
    sealed = envelope.seal(SECRET, org_id="org-a", purpose="p")
    flipped = bytes([sealed.ciphertext[0], sealed.ciphertext[1]]) + bytes([sealed.ciphertext[2] ^ 1]) + sealed.ciphertext[3:]
    with pytest.raises(CryptoError):
        envelope.open(Sealed(flipped, sealed.wrapped_key, sealed.key_id), org_id="org-a", purpose="p")
    with pytest.raises(CryptoError):
        # Lật một bit của byte cuối (tag GCM ngẫu nhiên): thay bằng b"\0" không đổi gì khi byte đó vốn là 0 (1/256 lượt).
        tampered_key = sealed.wrapped_key[:-1] + bytes([sealed.wrapped_key[-1] ^ 1])
        envelope.open(Sealed(sealed.ciphertext, tampered_key, sealed.key_id), org_id="org-a", purpose="p")
    with pytest.raises(CryptoError):
        local().open(sealed, org_id="org-a", purpose="p")


def test_errors_never_carry_the_secret():
    envelope = local()
    sealed = envelope.seal(SECRET, org_id="org-a", purpose="p")
    with pytest.raises(CryptoError) as caught:
        envelope.open(sealed, org_id="org-b", purpose="p")
    assert SECRET.decode() not in str(caught.value)


@pytest.fixture
def kms():
    with mock_aws():
        client = boto3.client("kms", region_name="ap-southeast-1")
        key_id = client.create_key(Description="cai envelope test")["KeyMetadata"]["Arn"]
        yield client, key_id


def test_kms_envelope_round_trips_with_the_org_context(kms):
    client, key_id = kms
    envelope = KmsEnvelope(client, key_id)
    sealed = envelope.seal(SECRET, org_id="org-a", purpose="provider-key:openai")
    assert sealed.key_id == key_id and SECRET not in sealed.ciphertext
    assert envelope.open(sealed, org_id="org-a", purpose="provider-key:openai") == SECRET


@pytest.mark.parametrize("org_id, purpose", [("org-b", "provider-key:openai"), ("org-a", "provider-key:anthropic")])
def test_kms_refuses_to_unwrap_under_another_context(kms, org_id, purpose):
    client, key_id = kms
    envelope = KmsEnvelope(client, key_id)
    sealed = envelope.seal(SECRET, org_id="org-a", purpose="provider-key:openai")
    with pytest.raises(CryptoError, match="KMS từ chối"):
        envelope.open(sealed, org_id=org_id, purpose=purpose)


def test_envelope_from_env_picks_kms_then_local_and_refuses_local_in_production(kms):
    client, key_id = kms
    assert isinstance(envelope_from_env({"CAI_KMS_KEY_ID": key_id}, kms_client=client), KmsEnvelope)
    master = base64.b64encode(os.urandom(32)).decode()
    assert isinstance(envelope_from_env({"CAI_LOCAL_ENVELOPE_KEY": master, "CAI_ENV": "local"}), LocalEnvelope)
    with pytest.raises(CryptoUnavailable, match="production"):
        envelope_from_env({"CAI_LOCAL_ENVELOPE_KEY": master, "CAI_ENV": "production"})
    with pytest.raises(CryptoUnavailable, match="CAI_LOCAL_ENVELOPE_KEY"):
        envelope_from_env({"CAI_ENV": "test"})
    with pytest.raises(CryptoUnavailable, match="base64"):
        envelope_from_env({"CAI_LOCAL_ENVELOPE_KEY": "not base64!", "CAI_ENV": "local"})
    with pytest.raises(CryptoUnavailable, match="32 byte"):
        envelope_from_env({"CAI_LOCAL_ENVELOPE_KEY": base64.b64encode(b"short").decode(), "CAI_ENV": "local"})


def test_data_key_provider_env_allows_the_host_secret_in_production(kms):
    """Spec 105 §5: host không có KMS (Railway) chọn rõ `CAI_DATA_KEY_PROVIDER=env`; mặc định production vẫn đòi KMS."""
    client, key_id = kms
    master = base64.b64encode(os.urandom(32)).decode()
    chosen = {"CAI_DATA_KEY_PROVIDER": "env", "CAI_LOCAL_ENVELOPE_KEY": master, "CAI_ENV": "production"}
    envelope = envelope_from_env(chosen)
    assert isinstance(envelope, LocalEnvelope)
    sealed = envelope.seal(SECRET, org_id="org-a", purpose="provider-key:openai")
    assert envelope_from_env(chosen).open(sealed, org_id="org-a", purpose="provider-key:openai") == SECRET
    # `env` thắng cả khi còn sót CAI_KMS_KEY_ID; thiếu khóa thì báo, không tự tạo file khóa.
    assert isinstance(envelope_from_env({**chosen, "CAI_KMS_KEY_ID": key_id}, kms_client=client), LocalEnvelope)
    with pytest.raises(CryptoUnavailable, match="CAI_LOCAL_ENVELOPE_KEY"):
        envelope_from_env({"CAI_DATA_KEY_PROVIDER": "env", "CAI_ENV": "local"})
    with pytest.raises(CryptoUnavailable, match="CAI_KMS_KEY_ID"):
        envelope_from_env({"CAI_DATA_KEY_PROVIDER": "kms", "CAI_LOCAL_ENVELOPE_KEY": master, "CAI_ENV": "production"})
    assert isinstance(envelope_from_env({"CAI_DATA_KEY_PROVIDER": "kms", "CAI_KMS_KEY_ID": key_id}, kms_client=client),
                      KmsEnvelope)
    with pytest.raises(CryptoUnavailable, match="CAI_DATA_KEY_PROVIDER"):
        envelope_from_env({"CAI_DATA_KEY_PROVIDER": "vault", "CAI_LOCAL_ENVELOPE_KEY": master, "CAI_ENV": "local"})


def test_rotated_local_key_still_opens_old_ciphertext_and_seals_with_the_new_one():
    old, new = os.urandom(32), os.urandom(32)
    sealed = LocalEnvelope(old).seal(SECRET, org_id="org-a", purpose="p")
    env = {"CAI_ENV": "test", "CAI_LOCAL_ENVELOPE_KEY": base64.b64encode(new).decode(),
           "CAI_LOCAL_ENVELOPE_KEY_PREVIOUS": f" {base64.b64encode(os.urandom(32)).decode()}, "
                                              f"{base64.b64encode(old).decode()} "}
    rotated = envelope_from_env(env)
    assert rotated.open(sealed, org_id="org-a", purpose="p") == SECRET
    fresh = rotated.seal(SECRET, org_id="org-a", purpose="p")
    assert fresh.key_id == LocalEnvelope(new).key_id != sealed.key_id
    with pytest.raises(CryptoError, match="khóa chủ khác"):
        LocalEnvelope(new).open(sealed, org_id="org-a", purpose="p")  # bỏ khóa cũ thì bản mã cũ không mở được
    with pytest.raises(CryptoUnavailable, match="PREVIOUS"):
        envelope_from_env({**env, "CAI_LOCAL_ENVELOPE_KEY_PREVIOUS": "not base64!"})


def test_local_dev_machine_creates_one_private_key_file_and_reuses_it(tmp_path):
    path = tmp_path / "nested" / "envelope.key"
    env = {"CAI_ENV": "local", "CAI_LOCAL_ENVELOPE_KEY_FILE": str(path)}
    first = envelope_from_env(env)
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600
    assert len(base64.b64decode(path.read_text())) == 32
    sealed = first.seal(SECRET, org_id="org-a", purpose="p")
    assert envelope_from_env(env).open(sealed, org_id="org-a", purpose="p") == SECRET  # tiến trình khác, cùng file
    assert list(path.parent.iterdir()) == [path]  # không sót file tạm
    with pytest.raises(CryptoUnavailable):  # chỉ máy dev tự tạo khóa; test/staging phải đặt khóa
        envelope_from_env({"CAI_ENV": "test", "CAI_LOCAL_ENVELOPE_KEY_FILE": str(path)})


def test_sealed_round_trips_through_json_and_blob_forms_without_the_plaintext():
    envelope = local()
    sealed = envelope.seal(SECRET, org_id="org-a", purpose="computer.profile")
    assert SECRET not in sealed.to_bytes() and SECRET.decode() not in str(sealed.to_json())
    for stored in (Sealed.from_bytes(sealed.to_bytes()), Sealed.from_json(sealed.to_json())):
        assert stored == sealed
        assert envelope.open(stored, org_id="org-a", purpose="computer.profile") == SECRET
    for broken in (b"not an envelope", b"CAIENV1\n\x00\x00\x00\x05nope!", sealed.to_bytes()[:12]):
        with pytest.raises(CryptoError):
            Sealed.from_bytes(broken)
    for broken in (None, {}, {**sealed.to_json(), "v": 2}, {**sealed.to_json(), "ciphertext": "không phải base64"}):
        with pytest.raises(CryptoError):
            Sealed.from_json(broken)


def test_module_helpers_use_the_environment_envelope(monkeypatch):
    monkeypatch.delenv("CAI_KMS_KEY_ID", raising=False)
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_LOCAL_ENVELOPE_KEY", base64.b64encode(os.urandom(32)).decode())
    stored = crypto.seal_text("org-a", "computer.login", "mật khẩu")
    assert "mật khẩu" not in str(stored)
    assert crypto.open_text("org-a", "computer.login", stored) == "mật khẩu"
    with pytest.raises(CryptoError):
        crypto.open_text("org-b", "computer.login", stored)
    assert crypto.default_envelope() is crypto.default_envelope()  # một envelope cho mỗi bộ giá trị env
    monkeypatch.setenv("CAI_LOCAL_ENVELOPE_KEY", base64.b64encode(os.urandom(32)).decode())
    with pytest.raises(CryptoError):  # đổi khóa chủ mà không giữ khóa cũ: bản mã cũ không mở được
        crypto.open_text("org-a", "computer.login", stored)
    monkeypatch.delenv("CAI_LOCAL_ENVELOPE_KEY")
    with pytest.raises(CryptoUnavailable):
        crypto.seal("org-a", "computer.login", b"x")


def test_module_helpers_read_the_data_key_provider(monkeypatch):
    """Railway (Spec 105 §4): production không có KMS, `CAI_DATA_KEY_PROVIDER=env` phải tới được `default_envelope()`."""
    monkeypatch.delenv("CAI_KMS_KEY_ID", raising=False)
    monkeypatch.setenv("CAI_ENV", "production")
    monkeypatch.setenv("CAI_LOCAL_ENVELOPE_KEY", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.delenv("CAI_DATA_KEY_PROVIDER", raising=False)
    with pytest.raises(CryptoUnavailable):
        crypto.seal("org-a", "computer.login", b"x")
    monkeypatch.setenv("CAI_DATA_KEY_PROVIDER", "env")
    stored = crypto.seal_text("org-a", "computer.login", "mật khẩu")
    assert crypto.open_text("org-a", "computer.login", stored) == "mật khẩu"
