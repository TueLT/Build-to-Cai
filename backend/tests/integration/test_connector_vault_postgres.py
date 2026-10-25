"""Kho token connector trên PostgreSQL (Spec 105 §4): `PostgresVault` dùng chung giữa replica, bản mã gắn với key."""

import uuid

import psycopg
import pytest
from cryptography.fernet import Fernet

import tests.connector_support  # noqa: F401 — thêm tools/ vào sys.path
from connector_kit.errors import OAuthFlowError
from connector_kit.vault import PostgresVault, vault_from_env


@pytest.fixture
def connect(database_url):
    dsn = database_url.replace("postgresql+psycopg://", "postgresql://")

    def open_connection():
        return psycopg.connect(dsn, autocommit=True, connect_timeout=5)

    yield open_connection
    with open_connection() as conn:
        conn.execute("DROP TABLE IF EXISTS connector_vault")


def test_postgres_vault_round_trip_shared_between_replicas(connect):
    key = Fernet.generate_key().decode()
    namespace = f"notes-{uuid.uuid4().hex[:8]}"
    first, second = PostgresVault(connect, namespace=namespace, key=key), PostgresVault(connect, namespace=namespace, key=key)
    account = "notes/org-a/a/0123456789abcdef"
    assert first.get(account) is None
    first.put(account, {"label": "a@example.test", "credentials": {"refresh_token": "very-secret"}})
    first.put("notes/org-a/u/user-1/a/fedcba9876543210", {"label": "b"})
    first.put("notes/org-ab/a/0000000000000000", {"label": "c"})
    # Replica khác thấy ngay (không cache), và chỉ thấy namespace của mình.
    assert second.get(account)["credentials"]["refresh_token"] == "very-secret"
    assert second.keys("notes/org-a/") == ("notes/org-a/a/0123456789abcdef", "notes/org-a/u/user-1/a/fedcba9876543210")
    assert PostgresVault(connect, namespace="other", key=key).keys() == ()
    second.put(account, {"label": "a2"})
    assert first.get(account) == {"label": "a2"}
    first.delete(account)
    first.delete(account)  # xóa lần hai không lỗi
    assert second.get(account) is None

    with connect() as conn:
        stored = conn.execute("SELECT sealed FROM connector_vault WHERE key = %s",
                              ("notes/org-ab/a/0000000000000000",)).fetchone()[0]
    assert b"example" not in bytes(stored) and b'"label"' not in bytes(stored)
    with pytest.raises(ValueError):
        first.put("../escape", {})


def test_postgres_vault_rejects_wrong_key_and_moved_rows(connect):
    key = Fernet.generate_key().decode()
    vault = PostgresVault(connect, namespace="notes", key=key)
    vault.put("notes/org-a/a/0123456789abcdef", {"credentials": {"refresh_token": "r1"}})
    with pytest.raises(OAuthFlowError) as raised:
        PostgresVault(connect, namespace="notes", key=Fernet.generate_key().decode()).get("notes/org-a/a/0123456789abcdef")
    assert raised.value.code == "store_unreadable"
    # Người ghi được database nhưng không có khóa chép bản mã sang tài khoản khác: không mở được.
    with connect() as conn:
        conn.execute("INSERT INTO connector_vault (namespace, key, sealed) SELECT namespace, %s, sealed FROM "
                     "connector_vault WHERE key = %s", ("notes/org-b/a/0123456789abcdef", "notes/org-a/a/0123456789abcdef"))
    with pytest.raises(OAuthFlowError) as raised:
        vault.get("notes/org-b/a/0123456789abcdef")
    assert raised.value.code == "store_unreadable"


def test_vault_from_env_postgres(connect, database_url, monkeypatch, tmp_path):
    dsn = database_url.replace("postgresql+psycopg://", "postgresql://")
    monkeypatch.setenv("CAI_CONNECTOR_VAULT", "postgres")
    monkeypatch.delenv("CAI_CONNECTOR_VAULT_DSN", raising=False)
    monkeypatch.setenv("CAI_CONNECTOR_LEDGER_DSN", dsn)
    monkeypatch.setenv("NOTES_STORE_KEY", Fernet.generate_key().decode())
    vault = vault_from_env("notes", file_env="NOTES_FILE", key_env="NOTES_STORE_KEY", default_file=tmp_path / "x.enc",
                           repo_root=tmp_path)
    assert isinstance(vault, PostgresVault)
    vault.put("notes/org-a/a/0123456789abcdef", {"label": "a"})
    assert vault.get("notes/org-a/a/0123456789abcdef") == {"label": "a"}
    assert not (tmp_path / "x.enc").exists()

    monkeypatch.setenv("NOTES_STORE_KEY", "not-a-fernet-key")
    with pytest.raises(SystemExit, match="NOTES_STORE_KEY"):
        vault_from_env("notes", file_env="NOTES_FILE", key_env="NOTES_STORE_KEY", default_file=tmp_path / "x.enc",
                       repo_root=tmp_path)
    monkeypatch.setenv("CAI_CONNECTOR_VAULT_DSN", "postgresql://nobody:wrong@127.0.0.1:1/none")
    monkeypatch.setenv("NOTES_STORE_KEY", Fernet.generate_key().decode())
    with pytest.raises(SystemExit, match="không kết nối được"):
        vault_from_env("notes", file_env="NOTES_FILE", key_env="NOTES_STORE_KEY", default_file=tmp_path / "x.enc",
                       repo_root=tmp_path)
