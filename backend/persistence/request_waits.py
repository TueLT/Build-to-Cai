"""Request active đang chờ người: trạng thái cho hàng chờ (Spec 029 §2) và hủy (Spec 030 B1).

Request active đứng ở điểm ổn định (không worker nào giữ lượt, cây run không còn run chạy dở) khi run
trong cây chờ human (approval/input/access) hoặc chờ việc giao cho người. Trạng thái này giữ slot của
hội thoại nên request `queued` phía sau chưa chạy.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, func, select, update

from harness.runtime.messages import platform_message
from persistence.audit import append_audit
from persistence.queue import TurnQueue
from persistence.run_tree import TERMINAL_RUN_STATUSES, close_run_tree, run_tree, tree_settled
from persistence.schema import proposals, runs, turn_requests

REQUEST_CANCELLED = "request_cancelled"


class RequestNotWaiting(Exception):
    """Request không (còn) ở trạng thái chờ người nên không hủy được (HTTP 409)."""


class RequestMissing(LookupError):
    pass


@dataclass(frozen=True)
class BlockingState:
    """Request active chặn hàng chờ: `running` (đang có lượt xử lý/run chạy) hoặc `waiting_human`.

    `waiting_run`: run đang `waiting_human` nông nhất trong cây (None khi cây chờ việc giao cho người).
    """

    status: str
    waiting_run: Any = None


def blocking_state(conn, request: Any) -> BlockingState:
    """Trạng thái request active theo cây run gốc của nó; lượt đang giữ lease tính là `running`."""
    if request.run_id is None or request.lease_expires_at is not None:
        return BlockingState("running")
    tree = run_tree(conn, request.run_id)
    if not tree or tree[0]["status"] in TERMINAL_RUN_STATUSES or not tree_settled(conn, tree):
        return BlockingState("running")
    waiting = next((run for run in tree if run["status"] == "waiting_human"), None)
    row = None
    if waiting is not None:
        row = conn.execute(select(runs).where(runs.c.run_id == waiting["run_id"])).one()
    return BlockingState("waiting_human", row)


def cancel_waiting_request(engine: Engine, *, org_id: str, request_id: str, expected_version: int,
                           actor_id: str) -> None:
    """Hủy request active đang chờ người: cả cây run `cancelled`, proposal đang chờ hết hạn, slot được giải phóng.

    Khóa request (FOR UPDATE) nên không worker nào mở được lượt resume trong lúc hủy (`begin_pass` cần lease
    NULL và status `active`); decision/reply đã ghi mà chưa resume sẽ không được áp dụng vì run không còn chờ.
    Proposal đang chờ của cây hết hạn ngay (`expires_at = now()`): decision sau đó bị 409 như proposal quá hạn.
    Request `cancelled` (`failure_code = request_cancelled`), audit `request.cancelled_waiting`, event
    `request.status_changed` và `run.status_changed` qua outbox.
    """
    message = platform_message("request.cancelled_waiting")
    with engine.begin() as conn:
        request = conn.execute(select(turn_requests).where(
            turn_requests.c.org_id == org_id, turn_requests.c.request_id == request_id).with_for_update()).one_or_none()
        if request is None:
            raise RequestMissing(request_id)
        if request.status != "active" or request.version != expected_version:
            raise RequestNotWaiting("request không còn active hoặc version khác")
        if blocking_state(conn, request).status != "waiting_human":
            raise RequestNotWaiting("request đang được xử lý, không ở trạng thái chờ người")
        tree_ids = [run["run_id"] for run in run_tree(conn, request.run_id)]
        close_run_tree(conn, request.run_id, status="cancelled", code=REQUEST_CANCELLED, message=message)
        conn.execute(update(proposals).where(
            proposals.c.org_id == org_id, proposals.c.run_id.in_(tree_ids), proposals.c.status == "pending",
            proposals.c.expires_at > func.now()).values(expires_at=func.now(), version=proposals.c.version + 1))
        TurnQueue._set_locked(conn, request_id, status="cancelled", failure_code=REQUEST_CANCELLED)
        append_audit(conn, org_id=org_id, actor_id=actor_id, event="request.cancelled_waiting",
                     resource_type="request", resource_id=request_id, decision="cancelled", run_id=request.run_id,
                     agent_id=request.target_agent_id, reason_code=REQUEST_CANCELLED)
