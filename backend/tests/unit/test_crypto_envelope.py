"""Mã hoá phong bì theo org (Spec 170 §4): local provider, KMS provider (stub botocore), xoay khóa, sai org/purpose."""

import base64
import os
import secrets

import boto3
import pytest
from botocore.stub import ANY, Stubber

from governance import crypto
from governance.crypto import DecryptionError, Envelope, KmsDataKeyProvider, LocalDataKeyProvider, open_sealed, seal
from runtime_config import ConfigurationError


def test_seal_round_trip_and_binary_form():
    provider = LocalDataKeyProvider(secrets.token_bytes(32))
    envelope = seal("org-a", "computer.profile", b"bi mat", provider=provider)
    assert b"bi mat" not in envelope.to_bytes() and "bi mat" not in str(envelope.to_json())
    assert open_sealed("org-a", "computer.profile", Envelope.from_bytes(envelope.to_bytes()), provider=provider) == \
        b"bi mat"
    assert open_sealed("org-a", "computer.profile", Envelope.from_json(envelope.to_json()), provider=provider) == \
        b"bi mat"
    # Mỗi lần seal một data key và nonce mới.
    assert seal("org-a", "computer.profile", b"bi mat", provider=provider).ciphertext != envelope.ciphertext


def test_wrong_org_or_purpose_cannot_open():
    provider = LocalDataKeyProvider(secrets.token_bytes(32))
    envelope = seal("org-a", "computer.login", b"mat khau", provider=provider)
    with pytest.raises(DecryptionError):
        open_sealed("org-b", "computer.login", envelope, provider=provider)
    with pytest.raises(DecryptionError):
        open_sealed("org-a", "computer.profile", envelope, provider=provider)
    tampered = Envelope(envelope.provider, envelope.key_id, envelope.wrapped_key, envelope.nonce,
                        envelope.ciphertext[:-1] + bytes([envelope.ciphertext[-1] ^ 1]))
    with pytest.raises(DecryptionError):
        open_sealed("org-a", "computer.login", tampered, provider=provider)
    with pytest.raises(ValueError):
        seal("org-a", "unknown.purpose", b"x", provider=provider)
    with pytest.raises(DecryptionError):
        Envelope.from_bytes(b"not an envelope")


def test_key_rotation_reads_old_envelopes():
    old_key, new_key = secrets.token_bytes(32), secrets.token_bytes(32)
    envelope = seal("org-a", "computer.session", b"token", provider=LocalDataKeyProvider(old_key))
    rotated = LocalDataKeyProvider(new_key, (old_key,))
    assert open_sealed("org-a", "computer.session", envelope, provider=rotated) == b"token"
    assert seal("org-a", "computer.session", b"x", provider=rotated).key_id == rotated.key_id
    with pytest.raises(DecryptionError):
        open_sealed("org-a", "computer.session", envelope, provider=LocalDataKeyProvider(new_key))


def test_env_provider_autogenerates_only_in_local_and_test(monkeypatch, tmp_path):
    monkeypatch.setenv("CAI_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("CAI_DATA_KEY", raising=False)
    monkeypatch.delenv("CAI_DATA_KEY_PROVIDER", raising=False)
    monkeypatch.setenv("CAI_ENV", "test")
    envelope = crypto.seal("org-a", "computer.profile", b"x")
    key_file = tmp_path / "data-key"
    assert key_file.exists() and (key_file.stat().st_mode & 0o777) == 0o600
    assert crypto.open_sealed("org-a", "computer.profile", envelope) == b"x"
    monkeypatch.setenv("CAI_ENV", "production")
    monkeypatch.setenv("CAI_DATA_DIR", str(tmp_path / "other"))
    with pytest.raises(ConfigurationError):
        crypto.data_key_provider()
    monkeypatch.setenv("CAI_DATA_KEY", base64.b64encode(os.urandom(32)).decode())
    assert crypto.data_key_provider().name == "local"
    monkeypatch.setenv("CAI_DATA_KEY", "too-short")
    with pytest.raises(ConfigurationError):
        crypto.data_key_provider()
    monkeypatch.setenv("CAI_DATA_KEY_PROVIDER", "kms")
    monkeypatch.delenv("CAI_KMS_KEY_ID", raising=False)
    with pytest.raises(ConfigurationError):
        crypto.data_key_provider()


def test_kms_provider_sends_encryption_context():
    client = boto3.client("kms", region_name="ap-southeast-1", aws_access_key_id="test", aws_secret_access_key="test")
    data_key = secrets.token_bytes(32)
    context = {"cai:org": "org-a", "cai:purpose": "computer.login"}
    with Stubber(client) as stub:
        stub.add_response("generate_data_key", {"Plaintext": data_key, "CiphertextBlob": b"wrapped",
                                                "KeyId": "arn:aws:kms:ap-southeast-1:1:key/k"},
                          {"KeyId": "alias/test-app-envelope", "KeySpec": "AES_256", "EncryptionContext": context})
        stub.add_response("decrypt", {"Plaintext": data_key, "KeyId": "arn:aws:kms:ap-southeast-1:1:key/k"},
                          {"CiphertextBlob": b"wrapped", "KeyId": "arn:aws:kms:ap-southeast-1:1:key/k",
                           "EncryptionContext": context})
        stub.add_client_error("decrypt", "InvalidCiphertextException",
                              expected_params={"CiphertextBlob": b"wrapped", "KeyId": ANY, "EncryptionContext": ANY})
        provider = KmsDataKeyProvider("alias/test-app-envelope", client=client)
        envelope = seal("org-a", "computer.login", b"mat khau", provider=provider)
        assert envelope.provider == "kms" and envelope.wrapped_key == b"wrapped"
        assert open_sealed("org-a", "computer.login", envelope, provider=provider) == b"mat khau"
        with pytest.raises(DecryptionError):
            open_sealed("org-a", "computer.login", envelope, provider=provider)
    with pytest.raises(DecryptionError):
        open_sealed("org-a", "computer.login", envelope, provider=LocalDataKeyProvider(secrets.token_bytes(32)))
