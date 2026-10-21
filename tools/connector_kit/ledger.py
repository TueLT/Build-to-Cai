"""Sổ chống trùng lời gọi ghi (Spec 130 §4, ADR 024 D5): idempotency key = `effect_key` của cAI trong `_meta`.

cAI không bao giờ gọi lại một effect đã gửi (`executing` → `unconfirmed`); sổ này là lớp thứ hai phía server, cho
trường hợp cùng effect tới hai lần (worker resume, hai replica). Slot = (namespace, tài khoản, key):

| Trạng thái slot | Lời gọi mới cùng key |
| --- | --- |
| không có | chạy, ghi `running` trước khi gọi nhà cung cấp |
| `done`, cùng đối số | trả lại kết quả đã ghi (`replayed: true`), không gọi nhà cung cấp |
| `done`/`running`/`unknown`, khác đối số | `idempotency_conflict` |
| `running` (đang chạy ở replica khác) | `write_in_progress` |
| `unknown` (lần trước `outcome_unknown`) | `outcome_unknown` (con người đối soát) |

Lời gọi thất bại chắc chắn (lỗi trước khi nhà cung cấp xử lý) xóa slot để lần sau chạy lại được.

Backend: `MemoryLedger` (một process; mặc định) và `PostgresLedger` (`CAI_CONNECTOR_LEDGER_DSN`, bảng
`connector_write_ledger` do server tự tạo trong database riêng của connector, không phải DB của cAI). Mục quá
`retention_days` bị dọn khi khởi động.
"""

import hashlib
import json
import os
import threading
from collections import OrderedDict
from collections.abc import Callable
from typing import Any, Protocol

from connector_kit import errors
from connector_kit.errors import ConnectorError

LEDGER_DSN_ENV = "CAI_CONNECTOR_LEDGER_DSN"
MAX_MEMORY_ENTRIES = 5000
RETENTION_DAYS = 7
STALE_RUNNING_SECONDS = 300
Slot = tuple[str, str, str]


def fingerprint(tool: str, args: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps([tool, args], sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


class WriteLedger(Protocol):
    def run(self, slot: Slot, digest: str, write: Callable[[], dict[str, Any]]) -> tuple[dict[str, Any], bool]: ...


def _existing(state: str, stored_digest: str, digest: str, result: dict[str, Any] | None) -> tuple[dict[str, Any], bool]:
    if stored_digest != digest:
        raise ConnectorError(errors.IDEMPOTENCY_CONFLICT, "idempotency key đã dùng cho lời gọi ghi khác; không ghi")
    if state == "done" and result is not None:
        return result, True
    if state == "running":
        raise ConnectorError(errors.WRITE_IN_PROGRESS, "lời gọi ghi cùng idempotency key đang chạy; không gửi lại")
    raise ConnectorError(errors.OUTCOME_UNKNOWN, "lần gọi trước với key này không rõ kết quả; cần kiểm tra trên nền "
                                                 "tảng, không gửi lại")


class MemoryLedger:
    def __init__(self, *, max_entries: int = MAX_MEMORY_ENTRIES) -> None:
        self._entries: OrderedDict[Slot, tuple[str, str, dict[str, Any] | None]] = OrderedDict()
        self._locks: dict[Slot, threading.Lock] = {}
        self._guard = threading.Lock()
        self._max = max_entries

    def run(self, slot: Slot, digest: str, write: Callable[[], dict[str, Any]]) -> tuple[dict[str, Any], bool]:
        with self._guard:
            lock = self._locks.setdefault(slot, threading.Lock())
        with lock:
            with self._guard:
                existing = self._entries.get(slot)
            if existing is not None:
                return _existing(existing[0], existing[1], digest, existing[2])
            with self._guard:
                self._entries[slot] = ("running", digest, None)
            try:
                payload = write()
            except ConnectorError as error:
                with self._guard:
                    if error.code == errors.OUTCOME_UNKNOWN:
                        self._entries[slot] = ("unknown", digest, None)
                    else:
                        self._entries.pop(slot, None)
                raise
            except Exception:
                with self._guard:
                    self._entries[slot] = ("unknown", digest, None)
                raise
            with self._guard:
                self._entries[slot] = ("done", digest, payload)
                while len(self._entries) > self._max:
                    old, _ = self._entries.popitem(last=False)
                    self._locks.pop(old, None)
        return payload, False


class PostgresLedger:
    """Sổ dùng chung giữa các replica. `connect` trả kết nối psycopg (autocommit)."""

    def __init__(self, connect: Callable[[], Any], *, retention_days: int = RETENTION_DAYS) -> None:
        self._connect = connect
        with self._connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS connector_write_ledger (
                namespace text NOT NULL, account_key text NOT NULL, idem_key text NOT NULL,
                fingerprint text NOT NULL, state text NOT NULL CHECK (state IN ('running', 'done', 'unknown')),
                result jsonb, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (namespace, account_key, idem_key))""")
            conn.execute("DELETE FROM connector_write_ledger WHERE created_at < now() - make_interval(days => %s)",
                         (retention_days,))

    def run(self, slot: Slot, digest: str, write: Callable[[], dict[str, Any]]) -> tuple[dict[str, Any], bool]:
        from psycopg.types.json import Jsonb

        with self._connect() as conn:
            claimed = conn.execute(
                "INSERT INTO connector_write_ledger (namespace, account_key, idem_key, fingerprint, state) "
                "VALUES (%s, %s, %s, %s, 'running') ON CONFLICT DO NOTHING RETURNING idem_key",
                (*slot, digest)).fetchone()
            if claimed is None:
                # Dòng `running` quá STALE_RUNNING_SECONDS: tiến trình ghi đã chết giữa chừng → không rõ kết quả.
                row = conn.execute(
                    "SELECT CASE WHEN state = 'running' AND updated_at < now() - make_interval(secs => %s) "
                    "THEN 'unknown' ELSE state END, fingerprint, result FROM connector_write_ledger "
                    "WHERE namespace = %s AND account_key = %s AND idem_key = %s",
                    (STALE_RUNNING_SECONDS, *slot)).fetchone()
                if row is None:  # slot vừa bị xóa (lời gọi trước thất bại chắc chắn): coi như đang chạy
                    raise ConnectorError(errors.WRITE_IN_PROGRESS, "lời gọi ghi cùng idempotency key vừa đổi trạng "
                                                                   "thái; thử lại sau")
                return _existing(row[0], row[1], digest, row[2])
        try:
            payload = write()
        except ConnectorError as error:
            with self._connect() as conn:
                if error.code == errors.OUTCOME_UNKNOWN:
                    conn.execute("UPDATE connector_write_ledger SET state = 'unknown', updated_at = now() WHERE "
                                 "namespace = %s AND account_key = %s AND idem_key = %s", slot)
                else:
                    conn.execute("DELETE FROM connector_write_ledger WHERE namespace = %s AND account_key = %s AND "
                                 "idem_key = %s", slot)
            raise
        except Exception:
            with self._connect() as conn:
                conn.execute("UPDATE connector_write_ledger SET state = 'unknown', updated_at = now() WHERE "
                             "namespace = %s AND account_key = %s AND idem_key = %s", slot)
            raise
        with self._connect() as conn:
            conn.execute("UPDATE connector_write_ledger SET state = 'done', result = %s, updated_at = now() WHERE "
                         "namespace = %s AND account_key = %s AND idem_key = %s", (Jsonb(payload), *slot))
        return payload, False


def ledger_from_env() -> WriteLedger:
    dsn = os.environ.get(LEDGER_DSN_ENV, "").strip()
    if not dsn:
        return MemoryLedger()
    import psycopg

    return PostgresLedger(lambda: psycopg.connect(dsn, autocommit=True, connect_timeout=5))
