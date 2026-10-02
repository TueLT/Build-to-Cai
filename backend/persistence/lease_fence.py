"""Fencing theo lượt xử lý request (Spec 044, finding A-2 của audit harness 01/10/2026).

Worker mở một lượt (claim hoặc `begin_pass`) nhận fencing token tăng đơn điệu (`turn_requests.fencing_token`, migration
0038) và đặt `PassFence` vào contextvar trong suốt lượt. Mọi lần ghi làm đổi tiến trình của cây run trong lượt gọi
`check_in(conn)` làm câu lệnh **đầu tiên** của transaction: `SELECT … FOR SHARE` dòng request với điều kiện còn giữ lượt;
không khớp → `LeaseLost`, transaction rollback, không ghi gì. `FOR SHARE` giữ tới commit nên lần ghi nguyên tử với việc
đổi token (`begin_pass`, `UPDATE`) và reclaim (`FOR UPDATE SKIP LOCKED`). Lần ghi đi qua kết nối khác (checkpoint của
LangGraph) dùng `guard()`: giữ `FOR SHARE` ở một transaction riêng trong suốt lần ghi.

Heartbeat gia hạn thất bại → `mark_lost()`: điểm kiểm kế tiếp raise ngay, không cần DB. Ngoài lượt (API, test in-process)
không có fence nên mọi hàm ở đây là no-op.

Cơ sở: Martin Kleppmann, "How to do distributed locking" (fencing token):
https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html — PostgreSQL row-level locks (`FOR SHARE`):
https://www.postgresql.org/docs/current/explicit-locking.html
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy import Connection, Engine, select

from persistence.schema import turn_requests


class LeaseLost(Exception):
    """Lượt không còn giữ lease của request (đã bị reclaim hoặc lượt khác đã mở): dừng, không ghi gì thêm.

    Không phải lỗi của run: worker bỏ lượt, không đánh dấu `failed`, không đổi `attempts` (Spec 044 §3 mục 7)."""

    def __init__(self, request_id: str, token: int) -> None:
        super().__init__(f"lượt {token} của request {request_id} đã mất lease")
        self.request_id = request_id
        self.token = token


class PassFence:
    """Lượt đang chạy: request gốc + fencing token. `lost` do heartbeat đặt (thread nền) hoặc do một lần kiểm thất bại."""

    def __init__(self, engine: Engine, request_id: str, token: int) -> None:
        self.engine = engine
        self.request_id = request_id
        self.token = token
        self.lost = False

    def mark_lost(self) -> None:
        self.lost = True

    def check_in(self, conn: Connection) -> None:
        """Kiểm còn giữ lượt trong transaction của `conn` và khóa `FOR SHARE` dòng request tới khi commit."""
        if self.lost:
            raise LeaseLost(self.request_id, self.token)
        held = conn.execute(
            select(turn_requests.c.request_id)
            .where(turn_requests.c.request_id == self.request_id, turn_requests.c.status == "active",
                   turn_requests.c.fencing_token == self.token, turn_requests.c.lease_expires_at.is_not(None))
            .with_for_update(read=True)
        ).first()
        if held is None:
            self.lost = True
            raise LeaseLost(self.request_id, self.token)

    @contextmanager
    def guard(self) -> Iterator[None]:
        """Giữ `FOR SHARE` (sau khi kiểm) trong suốt khối: dùng cho lần ghi trên kết nối khác (checkpoint)."""
        if self.lost:
            raise LeaseLost(self.request_id, self.token)
        with self.engine.begin() as conn:
            self.check_in(conn)
            yield


_current: ContextVar[PassFence | None] = ContextVar("cai_pass_fence", default=None)


def current() -> PassFence | None:
    return _current.get()


@contextmanager
def holding(fence: PassFence | None) -> Iterator[PassFence | None]:
    """Đặt fence của lượt cho khối (None = chạy ngoài lượt, không kiểm)."""
    reset = _current.set(fence)
    try:
        yield fence
    finally:
        _current.reset(reset)


def check_in(conn: Connection) -> None:
    """Điểm kiểm trong transaction ghi; no-op ngoài lượt. Gọi trước mọi câu lệnh khác của transaction."""
    fence = _current.get()
    if fence is not None:
        fence.check_in(conn)


@contextmanager
def guard() -> Iterator[None]:
    """Như `PassFence.guard` cho fence hiện hành; no-op ngoài lượt."""
    fence = _current.get()
    if fence is None:
        yield
        return
    with fence.guard():
        yield
