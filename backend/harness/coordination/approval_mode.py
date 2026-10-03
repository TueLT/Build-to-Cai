"""Chế độ duyệt của request (Spec 054 §1, ADR 014).

- `auto` (mặc định): kế hoạch tự áp dụng (không proposal/wait), bỏ cổng "có điều tra không?", agent điều phối nêu giả
  định thay vì hỏi lại. Slice 2 chưa có bộ duyệt tự động: effect vẫn chờ requester như `plan_first`.
- `plan_first`: hành vi của Spec 042 — kế hoạch chờ requester duyệt trước khi giao việc; mọi effect chờ requester.

Chế độ pin vào `turn_requests.approval_mode` lúc tạo request; cả cây run của request đọc qua request gốc (như cờ tạm
dừng của Spec 045). Đổi chế độ chỉ áp cho request kế tiếp, không bao giờ tự duyệt phiếu đang chờ.
"""

from typing import Literal

from sqlalchemy import Connection, Engine, select, text

from persistence.schema import turn_requests

ApprovalMode = Literal["auto", "plan_first"]
APPROVAL_MODES: tuple[ApprovalMode, ...] = ("auto", "plan_first")
DEFAULT_APPROVAL_MODE: ApprovalMode = "auto"
# State graph thiếu `approval_mode` (checkpoint trước Spec 054, test dựng graph trực tiếp) chạy như trước: chờ duyệt.
LEGACY_APPROVAL_MODE: ApprovalMode = "plan_first"


def _mode(value: object) -> ApprovalMode:
    return value if value in APPROVAL_MODES else LEGACY_APPROVAL_MODE  # type: ignore[return-value]


def _run(conn_or_engine: Connection | Engine, statement, params: dict | None = None):
    if isinstance(conn_or_engine, Engine):
        with conn_or_engine.connect() as conn:
            return conn.execute(statement, params or {}).scalar()
    return conn_or_engine.execute(statement, params or {}).scalar()


def approval_mode_for_request(conn_or_engine: Connection | Engine, org_id: str, request_id: str) -> ApprovalMode:
    """Chế độ đã pin của request; request không tồn tại → `plan_first` (fail closed: người duyệt)."""
    value = _run(conn_or_engine, select(turn_requests.c.approval_mode).where(
        turn_requests.c.org_id == org_id, turn_requests.c.request_id == request_id))
    return _mode(value)


_RUN_MODE_SQL = text(
    """
    WITH RECURSIVE up AS (
        SELECT run_id, parent_run_id, request_id, 0 AS depth FROM runs WHERE run_id = :run_id
        UNION ALL
        SELECT r.run_id, r.parent_run_id, r.request_id, u.depth + 1 FROM runs r JOIN up u ON r.run_id = u.parent_run_id
        WHERE u.depth < 64
    )
    SELECT t.approval_mode FROM up JOIN turn_requests t ON t.request_id = up.request_id
    WHERE up.parent_run_id IS NULL
    """
)


def approval_mode_for_run(conn_or_engine: Connection | Engine, run_id: str) -> ApprovalMode:
    """Chế độ của request gốc của cây chứa run; run không thuộc request (task, test) → `plan_first`."""
    return _mode(_run(conn_or_engine, _RUN_MODE_SQL, {"run_id": run_id}))


class PgApprovalModes:
    """Port `run_id → ApprovalMode` cho Coordinator (đặt `approval_mode` vào state đầu vào của run gốc và run con)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def __call__(self, run_id: str) -> ApprovalMode:
        return approval_mode_for_run(self._engine, run_id)
