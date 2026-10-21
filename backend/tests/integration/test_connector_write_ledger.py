"""Sổ chống ghi trùng dùng chung giữa replica của connector (Spec 130 §4): `PostgresLedger` trên PostgreSQL thật."""

import threading
import uuid

import psycopg
import pytest

import tests.connector_support  # noqa: F401 — thêm tools/ vào sys.path
from connector_kit import errors
from connector_kit.errors import ConnectorError
from connector_kit.ledger import PostgresLedger


@pytest.fixture
def ledger(database_url):
    dsn = database_url.replace("postgresql+psycopg://", "postgresql://")

    def connect():
        return psycopg.connect(dsn, autocommit=True, connect_timeout=5)

    yield PostgresLedger(connect), connect
    with connect() as conn:
        conn.execute("DROP TABLE IF EXISTS connector_write_ledger")


def test_postgres_ledger_replays_conflicts_and_unknown(ledger):
    store, connect = ledger
    namespace = f"notes-{uuid.uuid4().hex[:8]}"
    calls = []

    def write():
        calls.append(1)
        return {"id": "post-1"}

    assert store.run((namespace, "acct", "effect-1"), "d1", write) == ({"id": "post-1"}, False)
    assert store.run((namespace, "acct", "effect-1"), "d1", write) == ({"id": "post-1"}, True)
    assert len(calls) == 1
    with pytest.raises(ConnectorError) as raised:
        store.run((namespace, "acct", "effect-1"), "d2", write)
    assert raised.value.code == errors.IDEMPOTENCY_CONFLICT
    # Cùng key ở tài khoản khác là slot khác.
    assert store.run((namespace, "acct-2", "effect-1"), "d1", write)[1] is False

    def unknown():
        raise ConnectorError(errors.OUTCOME_UNKNOWN, "timeout sau khi gửi")

    with pytest.raises(ConnectorError):
        store.run((namespace, "acct", "effect-2"), "d1", unknown)
    with pytest.raises(ConnectorError) as raised:
        store.run((namespace, "acct", "effect-2"), "d1", write)
    assert raised.value.code == errors.OUTCOME_UNKNOWN

    def rejected():
        raise ConnectorError(errors.INVALID_ARGUMENT, "nhà cung cấp từ chối trước khi xử lý")

    with pytest.raises(ConnectorError):
        store.run((namespace, "acct", "effect-3"), "d1", rejected)
    assert store.run((namespace, "acct", "effect-3"), "d1", write)[1] is False

    # Replica chết giữa lúc ghi: dòng `running` cũ thành không rõ kết quả, không gửi lại.
    with connect() as conn:
        conn.execute("INSERT INTO connector_write_ledger (namespace, account_key, idem_key, fingerprint, state, "
                     "updated_at) VALUES (%s, 'acct', 'effect-4', 'd1', 'running', now() - interval '1 hour')",
                     (namespace,))
    with pytest.raises(ConnectorError) as raised:
        store.run((namespace, "acct", "effect-4"), "d1", write)
    assert raised.value.code == errors.OUTCOME_UNKNOWN


def test_postgres_ledger_concurrent_same_key_writes_once(ledger):
    store, _ = ledger
    namespace = f"notes-{uuid.uuid4().hex[:8]}"
    release = threading.Event()
    calls = []
    outcomes: list[str] = []

    def slow_write():
        calls.append(1)
        release.wait(5)
        return {"id": "post-2"}

    def worker():
        try:
            _, replayed = store.run((namespace, "acct", "effect-9"), "d1", slow_write)
            outcomes.append("replayed" if replayed else "wrote")
        except ConnectorError as error:
            outcomes.append(error.code)

    first = threading.Thread(target=worker)
    first.start()
    while not calls:
        threading.Event().wait(0.01)
    second = threading.Thread(target=worker)
    second.start()
    second.join(5)
    release.set()
    first.join(5)
    assert len(calls) == 1
    assert sorted(outcomes) == sorted(["wrote", errors.WRITE_IN_PROGRESS])
