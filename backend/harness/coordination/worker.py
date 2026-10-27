"""Worker: lấy request từ queue, chạy run, và resume run sau khi human quyết định.

Worker là nơi duy nhất chạy execution; API chỉ ghi intent bền (request, decision). Mỗi vòng
đều resolve lại context và kiểm quyền hiện hành, vì quyền có thể đã đổi sau khi request xếp hàng.

**Lượt xử lý, lease và attempt (B3/B5).** Mỗi lượt (claim request mới, hoặc resume sau decision,
reply, kết quả human task) giữ lease trên request gốc và gia hạn bằng heartbeat khi đang chạy. Lượt
tới điểm ổn định (run gốc chờ human/children hoặc kết thúc) thì nhả lease và đặt lại attempts.

- Lượt lỗi trong tiến trình hoặc worker chết (lease hết hạn) được xử lý như nhau (`_recover_locked`):
  run gốc đã kết thúc → kết thúc request; run gốc đang chờ hợp lệ (cây run không còn run
  `queued`/`running`) → **không reclaim**, chỉ nhả lease (lượt lỗi thì giữ attempts để resume lại);
  chưa có run gốc (lượt chết trước khi tạo run) → đưa request về `queued` ở đúng vị trí FIFO cũ;
  còn lại (cây có run dở hoặc dispatch dở) → **resume cùng run, cùng cây từ checkpoint** (C-1, audit
  01/10/2026; thay quyết định cũ "đóng cây `worker_interrupted`, chạy lại bằng run mới"): request giữ
  slot, nhả lease, giữ attempts và chờ backoff; `resume_interrupted_runs` mở lượt mới và chạy tiếp từng
  run dở bằng `Coordinator.retry_from_checkpoint` (run sâu nhất trước; run cha đang chờ con giữ nguyên
  `waiting_children` tới khi con xong), dispatch tiếp assignment dở. Effect đã duyệt bị cắt giữa lời
  gọi không bao giờ gọi lại: chạy lại `apply_effect` cùng `effect_key` đổi effect `executing` thành
  `unconfirmed` (`effect_outcome_unconfirmed`) để con người đối soát; reply/decision đã nhận vẫn thuộc
  run. Theo durable execution của LangGraph:
  https://docs.langchain.com/oss/python/langgraph/durable-execution
- Hết `max_attempts` lượt liên tiếp → dead letter: request và run `failed` (`attempts_exhausted`),
  audit, notification cho requester, slot conversation được giải phóng. R-02: cây đã có kết quả con xong (hoặc report
  của run gốc) → run gốc `succeeded` với kết quả một phần do platform lập, request `finished` (không mất phần đã có).
  Run bị đóng mà không resume
  (dead letter, proposal hết hạn, graph ngừng dùng, thiếu cấu hình) có effect tool còn `executing` →
  effect `unconfirmed`, không gọi lại.
- Proposal hết hạn (hạn duyệt ở Cài đặt › Tổ chức, Spec 177): run chờ duyệt không chờ mãi — `expire_approvals` đóng cả
  cây run (`approval_expired`, effect/bước không được áp dụng), giải phóng slot request/conversation và
  báo requester bằng notification `request.failed`. Decision trên proposal hết hạn vẫn 409 ở API.
- Backoff (Phase H): lượt thử kế tiếp của request (xếp lại hoặc resume lỗi) không bắt đầu trước
  `retry_backoff[attempts - 1]` giây (lấy phần tử cuối khi vượt danh sách); queue bỏ qua request
  chưa tới giờ, FIFO trong conversation giữ nguyên.
- Fencing (Spec 044): mỗi lượt mang fencing token (`turn_requests.fencing_token`, tăng đơn điệu) và chạy dưới
  `PassFence` (`persistence.lease_fence`). Gia hạn, kết thúc lượt, xử lý lượt lỗi và giải phóng slot theo token; mọi lần
  ghi trạng thái cây run và checkpoint trong lượt kiểm còn giữ lượt. Mất lease (heartbeat gia hạn thất bại hoặc lần kiểm
  thất bại) → `LeaseLost` ở điểm kiểm kế tiếp: lượt bị bỏ (`abandoned`/`lease_lost`, audit `worker.lease_lost`), không
  ghi trạng thái cuối, không đổi attempts; lượt của worker mới là lượt hợp lệ duy nhất.
"""

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, Engine, and_, func, insert, select, text, update

from governance.auth.actions import Action, ResourceType
from governance.auth.repository import PolicyNotFound
from governance.ports import PolicyRepository
from harness.coordination.orchestrator import ChildResultConflict, Coordinator, InvalidRunState
from harness.runtime.messages import platform_message, reading_in
from harness.runtime.types import ChildResult, DecisionInput, HumanTaskResult
from persistence.audit import append_audit
from persistence.human_tasks import TERMINAL_TASK_STATUSES, human_result_of
from persistence.identity import PgContextResolver
from persistence.lease_fence import LeaseLost, PassFence, current as current_fence, holding
from persistence.notifications import next_notification_sequence
from persistence.outbox import append_event
from persistence.queue import DEFAULT_LEASE_SECONDS, ClaimedRequest, TurnQueue
from agents.snapshot import GRAPH_VERSION
from persistence.run_configs import GraphVersionRetired, MissingRunConfiguration
from persistence.user_preferences import user_locale
from persistence.effect import mark_interrupted_effects
from persistence.harness_stores import PgRunStore
from persistence.run_tree import (
    IN_FLIGHT_RUN_STATUSES, TERMINAL_RUN_STATUSES, WAITING_RUN_STATUSES, interrupted_step, run_tree, tree_settled,
)
from persistence.schema import (
    assignments, decisions, messages, notifications, proposals, runs, run_config_snapshots, run_replies,
    routine_occurrences, routines, tasks, turn_requests,
)
from persistence.tenancy import in_current_scope, system_entry
from domain.canonical import proposal_content_digest
from task_services.org_context import acting_in_org
from task_services.platform import Denied, PlatformServices, reply_payload

# (org_id, agent_id) → coordinator; org là org của request/run (Spec 087 §7: agent cùng id ở nhiều org).
CoordinatorFactory = Callable[[str, str], Coordinator]
logger = logging.getLogger("cai.worker")

# Giá trị Project Lead duyệt 25/09/2026 (B5); runner đọc `CAI_WORKER_MAX_ATTEMPTS`.
DEFAULT_MAX_ATTEMPTS = 3
# Backoff giữa các lượt thử (Project Lead duyệt 25/09/2026); runner đọc `CAI_WORKER_RETRY_BACKOFF_SECONDS`.
DEFAULT_RETRY_BACKOFF_SECONDS: tuple[float, ...] = (30, 120, 480)
ATTEMPTS_EXHAUSTED = "attempts_exhausted"
WORKER_INTERRUPTED = "worker_interrupted"
# Lượt bị gián đoạn được resume cùng run từ checkpoint (C-1).
RESUME_FROM_CHECKPOINT = "resume_from_checkpoint"
APPROVAL_EXPIRED = "approval_expired"
# Lượt bị bỏ vì worker khác đã nhận lượt mới của request (Spec 044).
LEASE_LOST = "lease_lost"


@dataclass(frozen=True)
class Processed:
    request_id: str
    run_id: str | None
    status: str
    # Lý do khi request kết thúc mà không chạy (ví dụ `template_not_configured`).
    reason: str | None = None


class LeaseHeartbeat:
    """Gia hạn lease của một lượt trong thread nền cho tới khi lượt kết thúc.

    Lỗi DB khi gia hạn chỉ log rồi thử ở nhịp sau; gia hạn trả False (lượt đã bị reclaim) thì dừng và gọi `on_lost`
    (fence của lượt: điểm kiểm kế tiếp dừng lượt, Spec 044).
    """

    def __init__(self, renew: Callable[[], bool], interval_seconds: float, *, label: str,
                 on_lost: Callable[[], None] | None = None) -> None:
        self._renew = renew
        self._interval = interval_seconds
        self._label = label
        self._on_lost = on_lost
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.lost = False

    def __enter__(self) -> "LeaseHeartbeat":
        # Thread mới không mang context: gia hạn chạy ở phạm vi DB của lượt (Spec 110).
        self._thread = threading.Thread(target=in_current_scope(self._loop), name="cai-lease-heartbeat", daemon=True)
        self._thread.start()
        return self

    def _loop(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                if not self._renew():
                    self.lost = True
                    if self._on_lost is not None:
                        self._on_lost()
                    logger.warning("mất lease của %s (đã bị reclaim hoặc kết thúc)", self._label)
                    return
            except Exception:  # lỗi tạm thời của DB: thử lại ở nhịp sau
                logger.exception("gia hạn lease của %s lỗi", self._label)

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()


class Worker:
    def __init__(
        self,
        engine: Engine,
        *,
        services: PlatformServices,
        policies: PolicyRepository,
        coordinator_for_agent: CoordinatorFactory,
        coordinator_for_run: CoordinatorFactory | None = None,
        org_id: str | None = None,
        lease_seconds: float = DEFAULT_LEASE_SECONDS,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        retry_backoff_seconds: tuple[float, ...] = DEFAULT_RETRY_BACKOFF_SECONDS,
        compaction: Any = None,
        on_request_finished: Callable[[str], Any] | None = None,
        usage_gate: Any = None,
    ) -> None:
        if lease_seconds <= 0 or max_attempts < 1:
            raise ValueError("lease_seconds phải dương và max_attempts >= 1")
        if not retry_backoff_seconds or any(value < 0 for value in retry_backoff_seconds):
            raise ValueError("retry_backoff_seconds phải có ít nhất một giá trị không âm")
        self._engine = engine
        self._services = services
        self._policies = policies
        self._coordinator_for_agent = coordinator_for_agent
        self._coordinator_for_run = coordinator_for_run
        self._org_id = org_id
        self._queue: TurnQueue = services.queue
        self._resolver: PgContextResolver = services.resolver
        self._lease_seconds = lease_seconds
        self._max_attempts = max_attempts
        self._retry_backoff = tuple(retry_backoff_seconds)
        # Gia hạn 3 lần mỗi chu kỳ lease: lỡ một nhịp (DB chậm) vẫn còn biên trước khi hết hạn.
        self._heartbeat_seconds = lease_seconds / 3
        # Spec 055 §7: tóm tắt hội thoại (`HistoryCompactor`); None = history theo trần cũ (Spec 050 §8).
        self._compaction = compaction
        # Spec 031 §2 (Q12): dọn tài nguyên của cây run khi request xong (backend docker: container + run files area).
        self._on_request_finished = on_request_finished
        # Spec 122 §4: hạn mức chi tiêu tháng (`task_services.usage.UsageGate`); None = không chặn.
        self._usage_gate = usage_gate

    # --- Vòng lặp chính ---

    @system_entry("worker: nhận request kế tiếp của mọi org")
    def poll_once(self) -> Processed | None:
        """Claim một request và chạy tới điểm dừng đầu tiên (kết thúc hoặc chờ human).

        Lỗi của lượt không lan ra ngoài: request được xếp lại hoặc dead letter (`_pass_failed`).
        """
        claimed = self._queue.claim_next(org_id=self._org_id, lease_seconds=self._lease_seconds)
        if claimed is None:
            return None
        token = claimed.fencing_token
        try:
            # Spec 087 §7: lượt làm việc trong org của request (requester có thể ở nhiều org).
            with (self._heartbeat(claimed.request_id, token), acting_in_org(claimed.org_id),
                  self._reading_for(claimed.org_id, claimed.requester_id)):
                processed = self._process(claimed)
        except LeaseLost:
            return self._lease_lost(claimed.request_id, token, None)
        except Exception as exc:
            self._audit_child_result_conflict(exc)
            logger.exception("request %s lỗi ở lượt %s", claimed.request_id, token)
            return self._pass_failed(claimed.request_id, token)
        self._queue.end_pass(claimed.request_id, token)
        return processed

    @system_entry("worker: thu hồi lease hết hạn của mọi org")
    def reclaim_expired(self) -> list[Processed]:
        """Xử lý request có lease hết hạn (worker chết giữa lượt); lỗi của một item không chặn item khác."""
        results = []
        for request_id in self._queue.expired_request_ids(org_id=self._org_id):
            try:
                with self._engine.begin() as conn:
                    row = TurnQueue.lock_for_recovery(conn, request_id, expired=True)
                    if row is None:
                        continue  # heartbeat kịp gia hạn, hoặc worker khác đang xử lý
                    results.append(self._recover_locked(conn, row, crashed=True))
            except Exception:
                logger.exception("reclaim request %s lỗi; thử lại ở lượt sau", request_id)
        return results

    # --- Lượt xử lý: lease, lỗi, dead letter ---

    @contextmanager
    def _heartbeat(self, request_id: str, token: int) -> Iterator[PassFence]:
        """Lượt `token`: heartbeat gia hạn lease + fence cho mọi lần ghi trong lượt (Spec 044). Ra khỏi khối thì fence
        không còn hiệu lực, nên xử lý lượt lỗi (`_pass_failed`) chạy ngoài fence."""
        fence = PassFence(self._engine, request_id, token)
        heartbeat = LeaseHeartbeat(
            lambda: self._queue.renew_lease(request_id, token, lease_seconds=self._lease_seconds),
            self._heartbeat_seconds, label=f"request {request_id} lượt {token}", on_lost=fence.mark_lost)
        with heartbeat, holding(fence):
            yield fence

    def _lease_lost(self, request_id: str, token: int, run_id: str | None) -> Processed:
        """Lượt mất lease (Spec 044): bỏ lượt, không ghi trạng thái, không đổi attempts; chỉ log + audit."""
        logger.warning("request %s: lượt %s mất lease (worker khác đã nhận lượt mới); bỏ lượt, không ghi trạng thái",
                       request_id, token)
        try:
            with self._engine.begin() as conn:
                row = conn.execute(select(turn_requests.c.org_id, turn_requests.c.requester_id,
                                          turn_requests.c.target_agent_id, turn_requests.c.run_id)
                                   .where(turn_requests.c.request_id == request_id)).one()
                append_audit(conn, org_id=row.org_id, actor_id=row.requester_id, event="worker.lease_lost",
                             resource_type="request", resource_id=request_id, decision="abandoned",
                             run_id=run_id or row.run_id, agent_id=row.target_agent_id, reason_code=LEASE_LOST)
        except Exception:
            logger.exception("ghi audit mất lease của request %s lỗi", request_id)
        return Processed(request_id=request_id, run_id=run_id, status="abandoned", reason=LEASE_LOST)

    def _in_pass(self, run_id: str, work: Callable[[], Processed | None]) -> Processed | None:
        """Chạy một lượt resume dưới lease của request gốc; None nếu worker khác đang giữ lượt. Lượt làm việc trong org
        của run (Spec 087 §7), để context của requester dựng trong lượt ở đúng org đó; chữ platform của lượt theo ngôn
        ngữ của requester (Spec 140 §8e)."""
        org_id, initiator_id = self._run_owner(run_id)
        with acting_in_org(org_id), self._reading_for(org_id, initiator_id):
            return self._pass(run_id, work)

    def _run_owner(self, run_id: str) -> tuple[str | None, str | None]:
        with self._engine.connect() as conn:
            row = conn.execute(select(runs.c.org_id, runs.c.initiator_id).where(runs.c.run_id == run_id)).one_or_none()
        return (row.org_id, row.initiator_id) if row is not None else (None, None)

    def _locale_of(self, org_id: str | None, principal_id: str | None) -> str | None:
        """Ngôn ngữ tài khoản của người đọc chữ platform (Spec 140 §8e); lỗi đọc thì tiếng Việt, không chặn lượt."""
        if org_id is None or principal_id is None:
            return None
        try:
            with self._engine.connect() as conn:
                return user_locale(conn, org_id, principal_id)
        except Exception:  # noqa: BLE001 — ngôn ngữ chỉ là cách hiển thị
            logger.exception("không đọc được ngôn ngữ của %s", principal_id)
            return None

    def _reading_for(self, org_id: str | None, principal_id: str | None):
        return reading_in(self._locale_of(org_id, principal_id))

    def _pass(self, run_id: str, work: Callable[[], Processed | None]) -> Processed | None:
        request_id = self._root_request_id(run_id)
        if request_id is None:
            # Run không thuộc request (không có slot/lease): lỗi chỉ log, không chặn item khác.
            try:
                return work()
            except Exception as exc:
                self._audit_child_result_conflict(exc)
                logger.exception("resume run %s lỗi", run_id)
                return None
        token = self._queue.begin_pass(request_id, lease_seconds=self._lease_seconds)
        if token is None:
            return None
        try:
            with self._heartbeat(request_id, token):
                result = work()
        except LeaseLost:
            return self._lease_lost(request_id, token, run_id)
        except Exception as exc:
            self._audit_child_result_conflict(exc)
            logger.exception("resume run %s (request %s) lỗi ở lượt %s", run_id, request_id, token)
            return self._pass_failed(request_id, token)
        self._queue.end_pass(request_id, token)
        return result

    def _audit_child_result_conflict(self, exc: Exception) -> None:
        """Kết quả con khác nội dung bị từ chối (Spec 017 mục 4): ghi audit, không ghi nội dung kết quả."""
        if not isinstance(exc, ChildResultConflict):
            return
        try:
            with self._engine.begin() as conn:
                initiator = conn.execute(select(runs.c.initiator_id).where(
                    runs.c.org_id == exc.org_id, runs.c.run_id == exc.parent_run_id)).scalar_one()
                append_audit(conn, org_id=exc.org_id, actor_id=initiator, event="worker.child_result_conflict",
                             resource_type="assignment", resource_id=exc.assignment_id, decision="deny",
                             run_id=exc.parent_run_id, reason_code="child_result_conflict")
        except Exception:
            logger.exception("ghi audit kết quả con xung đột (assignment %s) lỗi", exc.assignment_id)

    def _pass_failed(self, request_id: str, token: int) -> Processed:
        with self._engine.begin() as conn:
            row = TurnQueue.lock_for_recovery(conn, request_id, token=token)
            if row is None:
                # Lượt đã bị reclaim hoặc request đã kết thúc bằng đường khác.
                return Processed(request_id=request_id, run_id=None, status="abandoned")
            return self._recover_locked(conn, row, crashed=False)

    def retry_delay(self, attempts: int) -> float:
        """Khoảng chờ trước lượt thử kế tiếp sau `attempts` lượt đã thất bại (1 → phần tử đầu)."""
        return self._retry_backoff[min(max(attempts, 1), len(self._retry_backoff)) - 1]

    def _recover_locked(self, conn: Connection, row: Any, *, crashed: bool) -> Processed:
        """Quyết định cho lượt không kết thúc bình thường; `row` là request đang bị khóa trong `conn`."""
        roots = self._request_roots(row.request_id, row.run_id)
        current = next((run for run in roots if run["run_id"] == row.run_id), None) or next(
            (run for run in roots if run["status"] not in TERMINAL_RUN_STATUSES), None)
        if current is not None and current["status"] in TERMINAL_RUN_STATUSES:
            # Run gốc đã kết thúc nhưng lượt chết trước khi giải phóng slot.
            TurnQueue.finish_locked(conn, row.request_id)
            return Processed(request_id=row.request_id, run_id=current["run_id"], status=current["status"])
        if (current is not None and current["status"] in WAITING_RUN_STATUSES
                and self._tree_settled(current["run_id"])):
            # Chờ hợp lệ giữ slot: không bao giờ reclaim. Worker chết sau điểm ổn định → chỉ nhả lease.
            if crashed:
                TurnQueue.release_locked(conn, row.request_id)
                return Processed(request_id=row.request_id, run_id=current["run_id"], status=current["status"],
                                 reason="lease_released")
            if row.attempts < self._max_attempts:
                # Resume lỗi trước khi run đổi trạng thái: lượt sau resume lại (sau backoff), attempts tính tiếp.
                TurnQueue.release_locked(conn, row.request_id, reset_attempts=False,
                                         retry_after_seconds=self.retry_delay(row.attempts))
                return Processed(request_id=row.request_id, run_id=current["run_id"], status="retrying")
        if row.attempts >= self._max_attempts:
            return self._dead_letter_locked(conn, row, roots)
        delay = self.retry_delay(row.attempts)
        if current is None:
            # Lượt chết trước khi tạo run gốc: chưa chạy gì, xếp lại ở vị trí FIFO cũ.
            TurnQueue.requeue_locked(conn, row.request_id, retry_after_seconds=delay)
            logger.warning("request %s được xếp lại (lượt %s/%s), thử lại sau %ss", row.request_id, row.attempts,
                           self._max_attempts, delay)
            return Processed(request_id=row.request_id, run_id=None, status="requeued")
        # C-1: cây có run/dispatch dở → resume cùng run từ checkpoint ở lượt sau (`resume_interrupted_runs`), không
        # đóng cây, không tạo run mới. Request giữ slot; attempts tính tiếp để dead letter khi lỗi lặp lại.
        TurnQueue.release_locked(conn, row.request_id, reset_attempts=False, retry_after_seconds=delay)
        logger.warning("request %s: lượt %s/%s bị gián đoạn, resume run %s từ checkpoint sau %ss", row.request_id,
                       row.attempts, self._max_attempts, current["run_id"], delay)
        return Processed(request_id=row.request_id, run_id=current["run_id"], status="retrying",
                         reason=RESUME_FROM_CHECKPOINT)

    def _dead_letter_locked(self, conn: Connection, row: Any, roots: list[dict[str, Any]]) -> Processed:
        """Hết lượt xử lý: request + run failed, audit, notification cho requester, giải phóng slot.

        R-02 (review 03/10/2026): cây đã có kết quả con xong (hoặc report của run gốc) → không bỏ phần đã có: run con chưa
        xong `failed` (`attempts_exhausted`), run gốc `succeeded` với kết quả một phần do platform lập
        (`Coordinator.partial_answer`, tin trong hội thoại), request `finished`, audit `worker.request_partial`."""
        with self._reading_for(row.org_id, row.requester_id):
            return self._dead_letter_as_requester(conn, row, roots)

    def _dead_letter_as_requester(self, conn: Connection, row: Any, roots: list[dict[str, Any]]) -> Processed:
        partial = self._partial_answers(roots, row.attempts)
        self._close_runs(roots, ATTEMPTS_EXHAUSTED, platform_message(
            "request.attempts_exhausted", attempts=str(row.attempts)), keep=set(partial))
        if partial:
            store = PgRunStore(self._engine)
            for run_id, output in partial.items():
                store.update(run_id, expected_status=set(IN_FLIGHT_RUN_STATUSES | WAITING_RUN_STATUSES),
                             status="succeeded", wait_reason=None, wait_id=None, wait_revision=None, proposal=None,
                             output=output, failure=None)
            TurnQueue.finish_locked(conn, row.request_id)
            append_audit(conn, org_id=row.org_id, actor_id=row.requester_id, event="worker.request_partial",
                         resource_type="request", resource_id=row.request_id, decision="partial",
                         run_id=row.run_id, agent_id=row.target_agent_id, reason_code=ATTEMPTS_EXHAUSTED)
            logger.error("request %s hết %s lượt thử; kết thúc với kết quả một phần", row.request_id, row.attempts)
            return Processed(request_id=row.request_id, run_id=row.run_id, status="succeeded",
                             reason=ATTEMPTS_EXHAUSTED)
        TurnQueue.fail_locked(conn, row.request_id, ATTEMPTS_EXHAUSTED)
        conn.execute(update(routine_occurrences).where(routine_occurrences.c.org_id == row.org_id,
            routine_occurrences.c.request_id == row.request_id).values(status="failed"))
        append_audit(conn, org_id=row.org_id, actor_id=row.requester_id, event="worker.request_failed",
                     resource_type="request", resource_id=row.request_id, decision="failed",
                     run_id=row.run_id, agent_id=row.target_agent_id, reason_code=ATTEMPTS_EXHAUSTED)
        notification_id = f"ntf:request-failed:{row.request_id}"
        sequence = next_notification_sequence(conn, row.org_id, row.requester_id)
        conn.execute(insert(notifications).values(
            notification_id=notification_id, org_id=row.org_id, recipient_id=row.requester_id,
            sequence=sequence, kind="request.failed", target_ref=row.conversation_id, source_agent_id=row.target_agent_id,
            summary=platform_message("request.attempts_exhausted", attempts=str(row.attempts))))
        append_event(conn, org_id=row.org_id, aggregate_type="notification", aggregate_id=notification_id,
                     event_type="notification.created",
                     payload={"notification_id": notification_id, "sequence": sequence},
                     audience={"user_ids": [row.requester_id]}, correlation_id=row.request_id)
        logger.error("request %s dead letter sau %s lượt", row.request_id, row.attempts)
        return Processed(request_id=row.request_id, run_id=row.run_id, status="failed", reason=ATTEMPTS_EXHAUSTED)

    def _partial_answers(self, roots: list[dict[str, Any]], attempts: int) -> dict[str, dict[str, Any]]:
        """Run gốc chưa kết thúc → output kết quả một phần (R-02); thiếu coordinator/cấu hình hoặc lỗi đọc → bỏ qua run
        đó (dead letter như cũ)."""
        note = platform_message("request.partial_after_failures", attempts=str(attempts))
        outputs: dict[str, dict[str, Any]] = {}
        for root in roots:
            if root["status"] in TERMINAL_RUN_STATUSES:
                continue
            try:
                build = getattr(self._owner_for_run(root["run_id"]), "partial_answer", None)
                output = build(root["run_id"], note) if build is not None else None
            except Exception:  # noqa: BLE001 — không lập được kết quả một phần: dead letter như cũ
                logger.exception("không lập được kết quả một phần cho run %s", root["run_id"])
                output = None
            if output:
                outputs[root["run_id"]] = output
        return outputs

    def _close_runs(self, roots: list[dict[str, Any]], code: str, message: str, *,
                    keep: set[str] = frozenset()) -> None:
        """Đóng mọi run chưa kết thúc trong cây của các run gốc (con trước, cha sau); run trong `keep` (run gốc kết thúc
        bằng kết quả một phần, R-02) không bị đóng ở đây.

        Run bị đóng không resume nữa: effect tool của cây còn `executing` (lượt bị cắt giữa lời gọi) thành
        `unconfirmed` để con người đối soát, không gọi lại (C-1)."""
        store = PgRunStore(self._engine)
        for root in roots:
            tree = self._run_tree(root["run_id"])
            for run in reversed(tree):
                if run["status"] in TERMINAL_RUN_STATUSES or run["run_id"] in keep:
                    continue
                store.update(run["run_id"], expected_status=set(IN_FLIGHT_RUN_STATUSES | WAITING_RUN_STATUSES),
                             status="failed", wait_reason=None, wait_id=None, wait_revision=None,
                             failure={"code": code, "message": message})
            with self._engine.begin() as conn:
                mark_interrupted_effects(conn, [run["run_id"] for run in tree])

    def _request_roots(self, request_id: str, attached_run_id: str | None) -> list[dict[str, Any]]:
        """Run gốc của request: run đã gắn và run gốc chưa kết thúc (lượt chết trước `attach_run`)."""
        with self._engine.connect() as conn:
            rows = conn.execute(select(runs.c.run_id, runs.c.status).where(
                runs.c.request_id == request_id, runs.c.parent_run_id.is_(None),
                (runs.c.run_id == attached_run_id) | runs.c.status.not_in(sorted(TERMINAL_RUN_STATUSES)),
            )).mappings().all()
        return [dict(row) for row in rows]

    def _run_tree(self, root_run_id: str) -> list[dict[str, Any]]:
        """Run gốc và mọi run con cháu, theo độ sâu tăng dần."""
        with self._engine.connect() as conn:
            return run_tree(conn, root_run_id)

    def _tree_settled(self, root_run_id: str) -> bool:
        """Cây run ở điểm ổn định (`persistence.run_tree.tree_settled`): không run nào chạy dở, không dispatch dở."""
        with self._engine.connect() as conn:
            return tree_settled(conn, run_tree(conn, root_run_id))

    def _root_request_id(self, run_id: str) -> str | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(runs.c.request_id, runs.c.parent_run_id).where(runs.c.run_id == run_id)).one()
            seen = {run_id}
            while row.parent_run_id is not None and row.parent_run_id not in seen:
                seen.add(row.parent_run_id)
                row = conn.execute(select(runs.c.request_id, runs.c.parent_run_id)
                                   .where(runs.c.run_id == row.parent_run_id)).one()
        return row.request_id

    # --- Lượt bị gián đoạn: resume cùng run từ checkpoint (C-1) ---

    _INTERRUPTED_SQL = text(
        """
        WITH RECURSIVE start AS (
            SELECT r.run_id FROM runs r
            WHERE r.status IN ('queued', 'running') AND (CAST(:org_id AS text) IS NULL OR r.org_id = :org_id)
            UNION
            SELECT a.parent_run_id FROM assignments a JOIN runs p ON p.run_id = a.parent_run_id
            WHERE a.result IS NULL AND (CAST(:org_id AS text) IS NULL OR a.org_id = :org_id) AND (
                (a.status = 'pending_dispatch' AND p.status = 'waiting_children')
                OR (a.status = 'dispatched' AND a.assignee_kind = 'agent'
                    AND NOT EXISTS (SELECT 1 FROM runs c WHERE c.run_id = a.child_run_id)))
            UNION
            -- Spec 055 §5: câu hỏi của run con chưa được cha xử lý (cha vẫn `waiting_children`).
            SELECT c.parent_run_id FROM runs c JOIN runs p ON p.run_id = c.parent_run_id
            WHERE c.status = 'waiting_parent' AND p.status = 'waiting_children'
              AND (CAST(:org_id AS text) IS NULL OR c.org_id = :org_id)
            UNION
            -- Spec 066 §3: chỉ dẫn mới cho run đang chờ con mà cây đã ổn định (không lượt nào đánh thức nó).
            SELECT r.run_id FROM runs r
            WHERE r.status = 'waiting_children' AND r.guidance_revision > r.guidance_seen_revision
              AND (CAST(:org_id AS text) IS NULL OR r.org_id = :org_id)
        ), up AS (
            SELECT r.run_id, r.parent_run_id, r.request_id, r.status FROM runs r JOIN start s ON s.run_id = r.run_id
            UNION
            SELECT r.run_id, r.parent_run_id, r.request_id, r.status FROM runs r JOIN up u ON r.run_id = u.parent_run_id
        )
        SELECT DISTINCT up.run_id AS root_run_id, t.request_id, t.requester_id, t.created_seq
        FROM up JOIN turn_requests t ON t.request_id = up.request_id
        WHERE up.parent_run_id IS NULL AND up.status NOT IN ('succeeded', 'failed', 'cancelled')
          AND t.status = 'active' AND t.lease_expires_at IS NULL
          AND (t.next_attempt_at IS NULL OR t.next_attempt_at <= now())
        ORDER BY t.created_seq
        """
    )
    # Trần số bước resume trong một lượt (mỗi bước chạy một run dở hoặc một dispatch dở tới điểm dừng).
    _MAX_RESUME_STEPS = 1000

    @system_entry("worker: tìm lượt bị gián đoạn của mọi org")
    def resume_interrupted_runs(self) -> list[Processed]:
        """Resume cây run bị gián đoạn (C-1): request `active` không ai giữ lease, đã qua backoff, mà cây run của nó còn
        run `running` hoặc assignment dispatch dở — lượt trước lỗi/worker chết giữa chừng (`_recover_locked`).

        Mở lượt dưới lease request gốc (`_in_pass`: attempts tính tiếp, lỗi lặp lại → backoff/dead letter như B5),
        rồi chạy tiếp cùng run từ checkpoint (`_resume_tree`). Chỉ xét cây gắn request (có lease); run không gắn
        request không có cơ chế chống chạy trùng nên không tự resume. Lỗi của một item không chặn item khác.
        """
        with self._engine.connect() as conn:
            rows = conn.execute(self._INTERRUPTED_SQL, {"org_id": self._org_id}).all()
        processed = []
        for row in rows:
            result = self._in_pass(row.root_run_id, lambda row=row: self._resume_tree(
                row.request_id, row.requester_id, row.root_run_id))
            if result is not None:
                processed.append(result)
        return processed

    def _resume_tree(self, request_id: str, requester_id: str, root_run_id: str) -> Processed | None:
        """Chạy tiếp mọi phần dở của cây tới điểm ổn định; trong lượt đang giữ lease của request.

        Thứ tự: run `running` sâu nhất trước (`retry_from_checkpoint`; con xong thì tự giao kết quả và đánh thức cha
        như đường thường, cha vẫn `waiting_children` tới lúc đó), rồi run con chưa kịp tạo (`resume_dispatch`), rồi
        assignment `pending_dispatch` (`dispatch_pending`). Run không resume được vì cấu hình (thiếu snapshot, phiên bản
        graph đã ngừng dùng) giữ đường thất bại cũ: cả cây `failed` với mã đó, request giải phóng.
        """
        if self._runs_status(root_run_id) in TERMINAL_RUN_STATUSES:
            return None
        previous = None
        for _ in range(self._MAX_RESUME_STEPS):
            with self._engine.connect() as conn:
                step = interrupted_step(conn, root_run_id)
            if step is None:
                break
            if step == previous:
                raise RuntimeError(f"resume cây {root_run_id} không tiến được ở bước {step}")
            previous = step
            kind, run_id, assignment_id = step
            try:
                coordinator = self._owner_for_run(run_id)
                if kind == "run":
                    history = None
                    if run_id == root_run_id:
                        # Chỉ dùng khi run gốc chưa có checkpoint nào (chạy lại từ state đầu vào).
                        def history():
                            return self._services.history_for_request(requester_id, request_id=request_id,
                                                                      budget=self._history_budget(request_id))
                    coordinator.retry_from_checkpoint(run_id, history=history)
                    coordinator.dispatch_pending(run_id)
                elif kind == "child":
                    coordinator.resume_dispatch(assignment_id)
                elif kind == "question":
                    coordinator.resume_parent_questions(run_id)
                elif kind == "guidance":
                    coordinator.resume_guidance(run_id)  # Spec 066 §3
                else:
                    coordinator.dispatch_pending(run_id)
            except MissingRunConfiguration as exc:
                self._fail_missing_config(run_id, exc)
                self._close_runs([{"run_id": root_run_id}], exc.code, exc.message)
                return Processed(request_id=request_id, run_id=root_run_id, status="failed", reason=exc.code)
        else:
            raise RuntimeError(f"resume cây {root_run_id} vượt {self._MAX_RESUME_STEPS} bước")
        status = self._runs_status(root_run_id)
        self._release_request(root_run_id, status)
        logger.info("request %s: đã resume cây run %s từ checkpoint -> %s", request_id, root_run_id, status)
        return Processed(request_id=request_id, run_id=root_run_id, status=status, reason=RESUME_FROM_CHECKPOINT)

    @system_entry("worker: tìm run có quyết định duyệt của mọi org")
    def resume_decided_runs(self) -> list[Processed]:
        """Resume run đang chờ approval mà human đã quyết định (decision lưu trước wakeup)."""
        processed: list[Processed] = []
        for run_id, proposal_id, revision, choice, comment, payload in self._decided_waits():
            def work(run_id=run_id, proposal_id=proposal_id, revision=revision, choice=choice, comment=comment,
                     payload=payload):
                try:
                    coordinator = self._owner_for_run(run_id)
                except MissingRunConfiguration as exc:
                    self._fail_missing_config(run_id, exc)
                    return Processed(request_id=proposal_id, run_id=run_id, status="failed", reason=exc.code)
                # Spec 042: kế hoạch người duyệt sửa (chỉ đi với approve) đi cùng decision tới graph.
                plan = (payload or {}).get("plan") if choice == "approve" else None
                # Spec 167 §6: bản người duyệt sửa (đã kiểm ở API) đi cùng decision tới graph.
                edited = (payload or {}).get("effect_payload") if choice == "approve" else None
                decision = DecisionInput(choice=choice, proposal_revision=revision, comment=comment, plan=plan,
                                         effect_payload=edited)
                try:
                    coordinator.decide(run_id, decision)
                except InvalidRunState:
                    return None  # run đã được resume bởi vòng khác
                coordinator.dispatch_pending(run_id)
                status = self._runs_status(run_id)
                self._release_request(run_id, status)
                return Processed(request_id=proposal_id, run_id=run_id, status=status)

            result = self._in_pass(run_id, work)
            if result is not None:
                processed.append(result)
        return processed

    @system_entry("worker: tìm thay đổi Template đã duyệt của mọi org")
    def apply_template_changes(self) -> list[Processed]:
        """Spec 058 §5: yêu cầu sửa Template đã có decision → áp bằng quyền người duyệt (approve) hoặc đóng run (reject /
        revise). Run nền tảng không có graph nên không đi qua `resume_decided_runs`."""
        from task_services.template_changes import TemplateChangeServices

        return [Processed(request_id=item["proposal_id"], run_id=item["run_id"], status=item["status"])
                for item in TemplateChangeServices(self._services).apply_decided(org_id=self._org_id)]

    # --- Proposal hết hạn ---

    @system_entry("worker: tìm đề xuất hết hạn của mọi org")
    def expire_approvals(self) -> list[Processed]:
        """Đóng run chờ duyệt mà proposal (đúng revision đang chờ) đã quá hạn và chưa có decision.

        Không áp dụng effect/bước: mọi run chưa kết thúc trong cây của run gốc `failed` với
        `approval_expired` (human task do các run đó giao bị hủy như khi run cha dừng), request
        `failed` cùng code để giải phóng slot conversation, occurrence routine `failed`, audit
        `worker.approval_expired` và notification `request.failed` cho requester. Lỗi của một item
        chỉ log, không chặn item khác.
        """
        results = []
        for run_id in self._expired_approval_waits():
            try:
                outcome = self._expire_approval(run_id)
            except Exception:
                logger.exception("đóng run %s có proposal hết hạn lỗi; thử lại ở lượt sau", run_id)
                continue
            if outcome is not None:
                results.append(outcome)
        return results

    def _expired_approval_statement(self):
        decided = select(decisions.c.decision_id).where(
            decisions.c.org_id == proposals.c.org_id, decisions.c.proposal_id == proposals.c.proposal_id,
            decisions.c.revision == proposals.c.revision).exists()
        statement = (
            select(runs.c.run_id)
            .select_from(runs.join(proposals, and_(
                proposals.c.org_id == runs.c.org_id,
                proposals.c.run_id == runs.c.run_id,
                proposals.c.proposal_id == runs.c.proposal["proposal_id"].astext,
                proposals.c.revision == runs.c.proposal["revision"].as_integer(),
            )))
            .where(runs.c.status == "waiting_human", runs.c.wait_reason == "approval",
                   proposals.c.status == "pending", proposals.c.expires_at < func.now(), ~decided)
        )
        if self._org_id is not None:
            statement = statement.where(runs.c.org_id == self._org_id)
        return statement

    def _expired_approval_waits(self) -> list[str]:
        with self._engine.connect() as conn:
            return list(conn.execute(self._expired_approval_statement()).scalars())

    def _expire_approval(self, run_id: str) -> Processed | None:
        with self._engine.connect() as conn:
            root = conn.execute(select(runs).where(runs.c.run_id == run_id)).one()
            seen = {root.run_id}
            while root.parent_run_id is not None and root.parent_run_id not in seen:
                seen.add(root.parent_run_id)
                root = conn.execute(select(runs).where(runs.c.run_id == root.parent_run_id)).one()
        with self._engine.begin() as conn:
            request = None
            if root.request_id is not None:
                request = conn.execute(select(turn_requests).where(turn_requests.c.request_id == root.request_id)
                                       .with_for_update(skip_locked=True)).one_or_none()
                if request is None or (request.status == "active" and request.lease_expires_at is not None):
                    return None  # một lượt khác đang giữ request; xét lại ở vòng sau
            # Kiểm lại dưới khóa: decision có thể vừa được ghi ngay trước khi hết hạn.
            if conn.execute(self._expired_approval_statement().where(runs.c.run_id == run_id)).first() is None:
                return None
            message = platform_message("approval.expired", locale=user_locale(conn, root.org_id, root.initiator_id))
            self._close_runs([{"run_id": root.run_id}], APPROVAL_EXPIRED, message)
            if request is not None and request.status == "active":
                TurnQueue.fail_locked(conn, request.request_id, APPROVAL_EXPIRED)
                conn.execute(update(routine_occurrences).where(routine_occurrences.c.org_id == root.org_id,
                    routine_occurrences.c.request_id == request.request_id).values(status="failed"))
            append_audit(conn, org_id=root.org_id, actor_id=root.initiator_id, event="worker.approval_expired",
                         resource_type="run", resource_id=run_id, decision="failed", run_id=run_id,
                         agent_id=root.agent_id, reason_code=APPROVAL_EXPIRED)
            notification_id = f"ntf:approval-expired:{root.run_id}"
            sequence = next_notification_sequence(conn, root.org_id, root.initiator_id)
            conn.execute(insert(notifications).values(
                notification_id=notification_id, org_id=root.org_id, recipient_id=root.initiator_id,
                sequence=sequence, kind="request.failed", target_ref=root.conversation_id or root.run_id, source_agent_id=root.agent_id,
                summary=message))
            append_event(conn, org_id=root.org_id, aggregate_type="notification", aggregate_id=notification_id,
                         event_type="notification.created",
                         payload={"notification_id": notification_id, "sequence": sequence},
                         audience={"user_ids": [root.initiator_id]}, correlation_id=root.request_id or root.run_id)
        logger.warning("run %s: proposal hết hạn, đã đóng run gốc %s", run_id, root.run_id)
        return Processed(request_id=root.request_id or run_id, run_id=root.run_id, status="failed",
                         reason=APPROVAL_EXPIRED)

    # --- Phiên bản graph đã ngừng dùng (Spec 015 §3) ---

    @system_entry("worker: tìm run pin graph cũ của mọi org")
    def retire_graph_versions(self) -> list[Processed]:
        """Kết thúc cây run gốc còn mở mà snapshot pin phiên bản graph khác phiên bản hiện hành.

        Checkpoint resume theo tên node nên không chạy tiếp được (Q15.7): mọi run chưa kết thúc trong
        cây `failed` với `graph_version_retired`, request `failed` cùng mã (giải phóng slot
        conversation), occurrence routine `failed`, audit `worker.graph_version_retired`, notification
        `request.failed` cho requester để tạo request mới. Như proposal hết hạn: bỏ qua request đang
        có lượt khác giữ lease; lỗi của một item chỉ log.
        """
        pinned = func.coalesce(run_config_snapshots.c.snapshot["graph_version"].astext, "")
        statement = (
            select(runs.c.run_id)
            .select_from(runs.join(run_config_snapshots, and_(run_config_snapshots.c.run_id == runs.c.run_id,
                                                              run_config_snapshots.c.org_id == runs.c.org_id)))
            .where(runs.c.parent_run_id.is_(None),
                   runs.c.status.in_(sorted(IN_FLIGHT_RUN_STATUSES | WAITING_RUN_STATUSES)),
                   pinned != str(GRAPH_VERSION))
            .order_by(runs.c.created_seq)
        )
        if self._org_id is not None:
            statement = statement.where(runs.c.org_id == self._org_id)
        with self._engine.connect() as conn:
            roots = list(conn.execute(statement).scalars())
        results = []
        for run_id in roots:
            try:
                outcome = self._retire_root(run_id)
            except Exception:
                logger.exception("đóng run %s pin phiên bản graph cũ lỗi; thử lại ở lượt sau", run_id)
                continue
            if outcome is not None:
                results.append(outcome)
        return results

    def _retire_root(self, run_id: str) -> Processed | None:
        code = GraphVersionRetired.code
        with self._engine.begin() as conn:
            root = conn.execute(select(runs).where(runs.c.run_id == run_id)).one()
            message = platform_message("run.graph_version_retired",
                                       locale=user_locale(conn, root.org_id, root.initiator_id))
            request = None
            if root.request_id is not None:
                request = conn.execute(select(turn_requests).where(turn_requests.c.request_id == root.request_id)
                                       .with_for_update(skip_locked=True)).one_or_none()
                if request is None or (request.status == "active" and request.lease_expires_at is not None):
                    return None  # một lượt khác đang giữ request; xét lại ở vòng sau
            self._close_runs([{"run_id": root.run_id}], code, message)
            if request is not None and request.status == "active":
                TurnQueue.fail_locked(conn, request.request_id, code)
                conn.execute(update(routine_occurrences).where(routine_occurrences.c.org_id == root.org_id,
                    routine_occurrences.c.request_id == request.request_id).values(status="failed"))
            append_audit(conn, org_id=root.org_id, actor_id=root.initiator_id, event="worker.graph_version_retired",
                         resource_type="run", resource_id=run_id, decision="failed", run_id=run_id,
                         agent_id=root.agent_id, reason_code=code)
            notification_id = f"ntf:graph-retired:{root.run_id}"
            sequence = next_notification_sequence(conn, root.org_id, root.initiator_id)
            conn.execute(insert(notifications).values(
                notification_id=notification_id, org_id=root.org_id, recipient_id=root.initiator_id,
                sequence=sequence, kind="request.failed", target_ref=root.conversation_id or root.run_id, source_agent_id=root.agent_id,
                summary=message))
            append_event(conn, org_id=root.org_id, aggregate_type="notification", aggregate_id=notification_id,
                         event_type="notification.created",
                         payload={"notification_id": notification_id, "sequence": sequence},
                         audience={"user_ids": [root.initiator_id]}, correlation_id=root.request_id or root.run_id)
        logger.warning("run %s pin phiên bản graph cũ, đã đóng cây run", run_id)
        return Processed(request_id=root.request_id or run_id, run_id=root.run_id, status="failed", reason=code)

    @system_entry("worker: tìm run có câu trả lời của mọi org")
    def resume_replied_runs(self) -> list[Processed]:
        statement = select(run_replies, messages.c.text, messages.c.attachment_refs).select_from(
            run_replies.join(runs, and_(
                run_replies.c.run_id == runs.c.run_id, run_replies.c.org_id == runs.c.org_id,
                run_replies.c.wait_id == runs.c.wait_id, run_replies.c.wait_revision == runs.c.wait_revision,
            )).join(messages, run_replies.c.message_id == messages.c.message_id)
        ).where(runs.c.status == "waiting_human", runs.c.wait_reason.in_(["input", "access"]))
        if self._org_id is not None:
            statement = statement.where(runs.c.org_id == self._org_id)
        with self._engine.connect() as conn:
            replies = conn.execute(statement).all()
        processed = []
        for reply in replies:
            result = self._in_pass(reply.run_id, lambda reply=reply: self._resume_reply(reply))
            if result is not None:
                processed.append(result)
        return processed

    def _resume_reply(self, reply) -> Processed | None:
        run = None
        try:
            run = self._services.get_run(reply.actor_id, run_id=reply.run_id)
            context = self._services.viewer(reply.actor_id)
            # Spec 055 §6: người được `ask_member` hỏi chỉ cung cấp dữ liệu (vẫn phải đọc được phòng — `get_run` ở trên),
            # không chạy agent nên không cần `agent.execute`; requester trả lời vẫn kiểm như cũ.
            if not (run.get("wait_addressee") == reply.actor_id and run["initiator_id"] != reply.actor_id):
                self._services.authorize(context, Action.AGENT_EXECUTE, ResourceType.AGENT, run["agent_id"])
            judgment = getattr(reply, "judgment", None)
            choice_answers = getattr(reply, "choice_answers", None)
            digest = proposal_content_digest(action="run.reply", recipient_ref=reply.run_id,
                canonical_payload=reply_payload(reply.wait_id, reply.wait_revision, reply.text, judgment,
                                                getattr(reply, "attachment_refs", None), choice_answers))
            self._services.authorize(context, Action.REQUEST_REPLY, ResourceType.REQUEST,
                reply.actor_id, payload_digest=digest)
            coordinator = self._owner_for_run(reply.run_id)
            resumed = coordinator.reply(reply.run_id, wait_id=reply.wait_id,
                wait_revision=reply.wait_revision, actor_id=reply.actor_id, text=reply.text, judgment=judgment,
                choice_answers=choice_answers)
        except MissingRunConfiguration as exc:
            self._fail_missing_config(reply.run_id, exc)
            return Processed(request_id=(run or {}).get("request_id") or reply.run_id, run_id=reply.run_id,
                             status="failed", reason=exc.code)
        except PolicyNotFound:
            # Org không có Template hiện hành: không có policy để kiểm reply (fail closed).
            self._fail_missing_config(reply.run_id, code="template_not_configured",
                                      message="Org chưa có Template hiện hành. Cần seed Template rồi tạo request mới.")
            return Processed(request_id=reply.run_id, run_id=reply.run_id, status="failed",
                             reason="template_not_configured")
        except (Denied, InvalidRunState):
            return None
        coordinator.dispatch_pending(resumed.run_id)
        status = self._runs_status(resumed.run_id)
        self._release_request(resumed.run_id, status)
        return Processed(request_id=run["request_id"], run_id=resumed.run_id, status=status)

    @system_entry("worker: tìm run được tiếp tục của mọi org")
    def resume_paused_runs(self) -> list[Processed]:
        """Tiếp tục run đã tạm dừng (Spec 045) khi requester đã gọi resume (cờ tạm dừng của request đã xóa).

        Mỗi run `waiting_human/paused` của request `active` không còn cờ: mở lượt dưới lease request gốc (`_in_pass`),
        kiểm lại `agent.execute` của requester trên agent của run (quyền có thể đã đổi trong lúc dừng; bị từ chối thì run
        giữ nguyên, requester hủy được), rồi `Coordinator.resume_paused` với chỉ dẫn của lần tiếp tục gần nhất. Mọi run
        đang dừng trong cây nhận cùng chỉ dẫn; run dừng ngay sau khi cờ được xóa (đua) cũng được tiếp tục ở đây.
        """
        from persistence.request_waits import resumable_paused_runs

        processed = []
        for paused in resumable_paused_runs(self._engine, self._org_id):
            result = self._in_pass(paused.run_id, lambda paused=paused: self._resume_paused(paused))
            if result is not None:
                processed.append(result)
        return processed

    def _resume_paused(self, paused) -> Processed | None:
        try:
            context = self._services.viewer(paused.requester_id)
            self._services.authorize(context, Action.AGENT_EXECUTE, ResourceType.AGENT, paused.agent_id)
            coordinator = self._owner_for_run(paused.run_id)
            resumed = coordinator.resume_paused(paused.run_id, wait_id=paused.wait_id,
                                                wait_revision=paused.wait_revision, actor_id=paused.requester_id,
                                                guidance=paused.guidance)
        except MissingRunConfiguration as exc:
            self._fail_missing_config(paused.run_id, exc)
            return Processed(request_id=paused.request_id, run_id=paused.run_id, status="failed", reason=exc.code)
        except PolicyNotFound:
            # Như reply: org không còn Template hiện hành thì không kiểm được quyền (fail closed).
            self._fail_missing_config(paused.run_id, code="template_not_configured",
                                      message="Org chưa có Template hiện hành. Cần seed Template rồi tạo request mới.")
            return Processed(request_id=paused.request_id, run_id=paused.run_id, status="failed",
                             reason="template_not_configured")
        except (Denied, InvalidRunState):
            return None
        coordinator.dispatch_pending(resumed.run_id)
        status = self._runs_status(resumed.run_id)
        self._release_request(resumed.run_id, status)
        return Processed(request_id=paused.request_id, run_id=resumed.run_id, status=status, reason="resume_paused")

    @system_entry("worker: tìm run hết thời gian chờ provider của mọi org")
    def resume_backoff_runs(self) -> list[Processed]:
        """Chạy tiếp run đã chờ provider (Spec 051 §3) khi tới `resume_after`.

        Mỗi run `waiting_human/provider_backoff` có `resume_after ≤ now()`, request gốc `active` và không cờ tạm dừng: mở
        lượt dưới lease request gốc (`_in_pass`, fencing token mới), kiểm lại `agent.execute` của requester trên agent của
        run (bị từ chối thì run giữ nguyên, requester hủy được), rồi `Coordinator.resume_backoff` — cùng run_id, cùng
        thread; lượt model chạy lại, tool đã xong và việc đã giao không chạy lại. Trước đó: run chờ provider của request
        đã có cờ tạm dừng chuyển sang `paused` (requester tiếp tục kèm chỉ dẫn như mọi run dừng).
        """
        from persistence.request_waits import pause_flagged_backoff_runs, resumable_backoff_runs

        pause_flagged_backoff_runs(self._engine, self._org_id)
        processed = []
        for waiting in resumable_backoff_runs(self._engine, self._org_id):
            result = self._in_pass(waiting.run_id, lambda waiting=waiting: self._resume_backoff(waiting))
            if result is not None:
                processed.append(result)
        return processed

    def _resume_backoff(self, waiting) -> Processed | None:
        try:
            context = self._services.viewer(waiting.requester_id)
            self._services.authorize(context, Action.AGENT_EXECUTE, ResourceType.AGENT, waiting.agent_id)
            coordinator = self._owner_for_run(waiting.run_id)
            resumed = coordinator.resume_backoff(waiting.run_id, wait_id=waiting.wait_id,
                                                 wait_revision=waiting.wait_revision, waited_ms=waiting.waited_ms)
        except MissingRunConfiguration as exc:
            self._fail_missing_config(waiting.run_id, exc)
            return Processed(request_id=waiting.request_id, run_id=waiting.run_id, status="failed", reason=exc.code)
        except PolicyNotFound:
            self._fail_missing_config(waiting.run_id, code="template_not_configured",
                                      message="Org chưa có Template hiện hành. Cần seed Template rồi tạo request mới.")
            return Processed(request_id=waiting.request_id, run_id=waiting.run_id, status="failed",
                             reason="template_not_configured")
        except (Denied, InvalidRunState):
            return None
        coordinator.dispatch_pending(resumed.run_id)
        status = self._runs_status(resumed.run_id)
        self._release_request(resumed.run_id, status)
        return Processed(request_id=waiting.request_id, run_id=resumed.run_id, status=status,
                         reason="resume_provider_backoff")

    @system_entry("worker: tìm run chờ bị dừng của mọi org")
    def stop_waiting_runs(self) -> list[Processed]:
        """Spec 055 §4: run có cờ Dừng (của chính nó hoặc run tổ tiên được bấm Dừng) đang chờ người/chờ provider/tạm dừng
        — không có điểm an toàn nào tới — được đóng với kết quả một phần `stopped_by_user`; run con giao kết quả cho cha
        và cha làm tiếp trong cùng lượt. Mỗi run dưới lease request gốc (`_in_pass`); phiếu đang chờ của run hết hạn
        trước. Run đang chạy tự dừng ở điểm an toàn của graph, không qua đây."""
        from persistence.run_steering import stopped_waiting_runs

        processed = []
        for stopped in stopped_waiting_runs(self._engine, self._org_id):
            result = self._in_pass(stopped.run_id, lambda stopped=stopped: self._stop_waiting(stopped))
            if result is not None:
                processed.append(result)
        return processed

    def _stop_waiting(self, stopped) -> Processed | None:
        from persistence.run_steering import expire_run_proposals

        try:
            coordinator = self._owner_for_run(stopped.run_id)
            with self._engine.connect() as conn:
                org_id = conn.execute(select(runs.c.org_id).where(runs.c.run_id == stopped.run_id)).scalar_one()
            expire_run_proposals(self._engine, org_id, stopped.run_id)
            ended = coordinator.stop_waiting(stopped.run_id, wait_id=stopped.wait_id,
                                             wait_revision=stopped.wait_revision)
        except MissingRunConfiguration as exc:
            self._fail_missing_config(stopped.run_id, exc)
            return Processed(request_id=stopped.request_id, run_id=stopped.run_id, status="failed", reason=exc.code)
        except InvalidRunState:
            return None
        if ended.parent_run_id:
            coordinator.dispatch_pending(ended.parent_run_id)
        self._release_request(ended.run_id, ended.status)
        return Processed(request_id=stopped.request_id, run_id=ended.run_id, status=ended.status,
                         reason="stopped_by_user")

    @system_entry("worker: tìm kết quả task của người ở mọi org")
    def resume_human_results(self) -> list[Processed]:
        """Đưa kết quả human task (người nhận gửi hoặc requester hủy, S4) vào run cha.

        API chỉ ghi kết quả lên task; worker ghi vào assignment như kết quả child rồi resume run cha
        khi mọi sibling xong (`deliver_child_result`, Spec 009 §3 bước 5). Idempotent: assignment
        đã có kết quả không được ghi lại.
        """
        statement = (
            select(assignments.c.assignment_id, assignments.c.parent_run_id, assignments.c.delegation_key,
                   assignments.c.target_agent_id, tasks.c.task_id, tasks.c.result_payload)
            .select_from(assignments.join(tasks, and_(tasks.c.org_id == assignments.c.org_id,
                                                      tasks.c.task_id == assignments.c.task_id)))
            .where(assignments.c.assignee_kind == "user", assignments.c.result.is_(None),
                   tasks.c.status.in_(sorted(TERMINAL_TASK_STATUSES)))
            .order_by(tasks.c.created_seq)
        )
        if self._org_id is not None:
            statement = statement.where(assignments.c.org_id == self._org_id)
        with self._engine.connect() as conn:
            rows = conn.execute(statement).all()
        processed = []
        for row in rows:
            raw = human_result_of(row.result_payload)
            if raw is None:
                continue  # task đóng bởi đường khác, không có kết quả người nhận
            result = ChildResult(
                assignment_id=row.assignment_id, delegation_key=row.delegation_key, child_run_id=None,
                agent_id=row.target_agent_id, status="succeeded", assignee_kind="user",
                human_result=HumanTaskResult.model_validate(raw),
            )

            def work(row=row, result=result):
                try:
                    coordinator = self._owner_for_run(row.parent_run_id)
                    coordinator.deliver_child_result(result)
                except MissingRunConfiguration as exc:
                    self._fail_missing_config(row.parent_run_id, exc)
                    return Processed(request_id=row.task_id, run_id=row.parent_run_id, status="failed",
                                     reason=exc.code)
                status = self._runs_status(row.parent_run_id)
                self._release_request(row.parent_run_id, status)
                return Processed(request_id=row.task_id, run_id=row.parent_run_id, status=status)

            outcome = self._in_pass(row.parent_run_id, work)
            if outcome is not None:
                processed.append(outcome)
        return processed

    # Vòng quét lost wake-up chuyển thể hành vi (không copy code) từ Hermes Agent
    # `tools/async_delegation.py` (`sweep_orphaned_completions`/`restore_undelivered_completions`),
    # commit be59f0411e8fffa1e6f48425f7885c5c6badb705, Copyright (c) 2025 Nous Research, MIT License
    # (toàn văn trong docs/implementation/hermes-harness-provenance.md). Khác Hermes: PostgreSQL là nguồn
    # sự thật, claim bằng lease request gốc + CAS trạng thái run cha, không có hàng đợi trong process.
    @system_entry("worker: tìm assignment đã xong của mọi org")
    def resume_completed_assignments(self) -> list[Processed]:
        """Resume run cha `waiting_children` mà mọi assignment đã có kết quả bền (Spec 017 mục 1).

        Đường thường resume cha ngay sau khi ghi kết quả con cuối (`deliver_child_result`); worker chết
        giữa lúc commit kết quả và lúc đánh thức cha thì cha treo mãi. Mỗi vòng worker quét lại từ DB;
        lease request gốc (`_in_pass`) và CAS `waiting_children → running` bảo đảm chỉ resume một lần.
        Assignment còn chờ duyệt/dispatch/kết quả (result NULL) làm run cha không đủ điều kiện.
        """
        has_assignment = select(assignments.c.assignment_id).where(
            assignments.c.org_id == runs.c.org_id, assignments.c.parent_run_id == runs.c.run_id).exists()
        has_open_assignment = select(assignments.c.assignment_id).where(
            assignments.c.org_id == runs.c.org_id, assignments.c.parent_run_id == runs.c.run_id,
            assignments.c.result.is_(None)).exists()
        statement = (select(runs.c.run_id)
                     .where(runs.c.status == "waiting_children", has_assignment, ~has_open_assignment)
                     .order_by(runs.c.created_at, runs.c.run_id))
        if self._org_id is not None:
            statement = statement.where(runs.c.org_id == self._org_id)
        with self._engine.connect() as conn:
            parent_ids = list(conn.execute(statement).scalars())
        processed = []
        for parent_run_id in parent_ids:
            def work(parent_run_id=parent_run_id):
                try:
                    resumed = self._owner_for_run(parent_run_id).resume_completed_assignments(parent_run_id)
                except MissingRunConfiguration as exc:
                    self._fail_missing_config(parent_run_id, exc)
                    return Processed(request_id=self._root_request_id(parent_run_id) or parent_run_id,
                                     run_id=parent_run_id, status="failed", reason=exc.code)
                if resumed is None:
                    return None  # worker khác đã resume, hoặc run cha không còn đủ điều kiện
                status = self._runs_status(parent_run_id)
                self._release_request(parent_run_id, status)
                return Processed(request_id=self._root_request_id(parent_run_id) or parent_run_id,
                                 run_id=parent_run_id, status=status)

            outcome = self._in_pass(parent_run_id, work)
            if outcome is not None:
                processed.append(outcome)
        return processed

    def _owner_for_run(self, run_id):
        """Coordinator đẩy run này (graph hợp nhất: mọi run, kể cả run con, chạy trên graph của agent
        của chính nó trong family của snapshot đã pin; Spec 015)."""
        if self._coordinator_for_run is not None:
            return self._coordinator_for_run(run_id)
        with self._engine.connect() as conn:
            row = conn.execute(select(runs.c.org_id, runs.c.agent_id).where(runs.c.run_id == run_id)).one()
        return self._coordinator_for_agent(row.org_id, row.agent_id)

    def _fail_missing_config(self, run_id, exc: MissingRunConfiguration | None = None, *, code=None, message=None):
        """Kết thúc run (và mọi run cha tới run gốc) không chạy tiếp được, giải phóng request.

        Mã theo exception: `missing_run_configuration` hoặc `graph_version_retired` (Spec 015 §3).
        """
        code = code or (exc.code if exc is not None else MissingRunConfiguration.code)
        message = message or (exc.message if exc is not None else MissingRunConfiguration.message)
        store = PgRunStore(self._engine)
        current = store.get(run_id)
        while True:
            if current.status not in TERMINAL_RUN_STATUSES:
                store.update(current.run_id, status="failed", wait_reason=None, wait_id=None,
                    wait_revision=None, failure={"code": code, "message": message})
            if current.parent_run_id is None:
                self._release_request(current.run_id, "failed")
                break
            current = store.get(current.parent_run_id)

    # --- Nội bộ ---

    def _process(self, claimed: ClaimedRequest) -> Processed:
        context = self._resolver.resolve_viewer_context(claimed.org_id, claimed.requester_id)
        try:
            # Org chưa có Template hiện hành: không có policy/agent để chạy (kiểm trước cả khi
            # requester không còn resolve được, để lý do kết thúc rõ ràng).
            self._policies.current_policy(claimed.org_id)
            # Kiểm qua đường có audit của PlatformServices; approval rule trên agent.execute
            # (chưa có luồng duyệt cho chạy agent) cũng chặn như deny.
            allowed = context is not None and self._authorized(
                context, Action.AGENT_EXECUTE, ResourceType.AGENT, claimed.target_agent_id)
            # Routine dùng quyền creator hiện hành, không authority riêng của scheduler.
            allowed = allowed and self._routine_allowed(claimed, context)
        except PolicyNotFound as exc:
            # Kết thúc request với lý do rõ ràng thay vì lỗi lặp lại mỗi vòng (không có fallback
            # file, Spec 009 Phase F).
            logger.warning("request %s thất bại: %s", claimed.request_id, exc)
            self._queue.finish(org_id=claimed.org_id, request_id=claimed.request_id, expected_version=claimed.version,
                              fencing_token=claimed.fencing_token)
            self._deny_routine_occurrence(claimed)
            return Processed(request_id=claimed.request_id, run_id=None, status="failed",
                             reason="template_not_configured")
        if allowed and self._agent_disabled(claimed.org_id, claimed.target_agent_id):
            # Agent bị tắt sau khi request xếp hàng (Spec 014 §3): không chạy, giải phóng slot, ghi audit.
            self._queue.finish(org_id=claimed.org_id, request_id=claimed.request_id, expected_version=claimed.version,
                              fencing_token=claimed.fencing_token)
            self._deny_routine_occurrence(claimed)
            with self._engine.begin() as conn:
                append_audit(conn, org_id=claimed.org_id, actor_id=claimed.requester_id, event="worker.request_skipped",
                             resource_type="request", resource_id=claimed.request_id, decision="deny",
                             agent_id=claimed.target_agent_id, reason_code="agent_disabled")
            return Processed(request_id=claimed.request_id, run_id=None, status="denied", reason="agent_disabled")
        if not allowed:
            # Quyền có thể đã bị thu hồi sau khi request xếp hàng: không chạy, giải phóng slot.
            self._queue.finish(
                org_id=claimed.org_id, request_id=claimed.request_id, expected_version=claimed.version,
                fencing_token=claimed.fencing_token,
            )
            self._deny_routine_occurrence(claimed)
            return Processed(request_id=claimed.request_id, run_id=None, status="denied")

        # Spec 122 §4: tenant đã dùng hết hạn mức tháng (khóa nền tảng) → request mới không chạy (request xếp trước khi
        # chạm hạn mức, routine). Agent trên khóa riêng của org vẫn chạy.
        if self._usage_gate is not None and self._usage_gate.blocked(claimed.org_id, [claimed.target_agent_id]):
            from task_services.usage import USAGE_CAP_REACHED
            return self._fail_request(claimed, USAGE_CAP_REACHED, "request.usage_cap_reached")
        # Spec 055 §7: đầu lượt — vượt ngưỡng cứng thì chờ tóm tắt hội thoại; quá trần input thật của model mà không tóm
        # được thì request lỗi `history_too_long` (không bao giờ cắt lượt cũ).
        from harness.coordination.history_compactor import HistoryTooLong
        try:
            budget = self._compaction.prepare(claimed.request_id) if self._compaction is not None else None
        except HistoryTooLong:
            return self._fail_history_too_long(claimed)
        try:
            history = self._services.history_for_request(claimed.requester_id, request_id=claimed.request_id,
                                                         budget=budget)
        except Denied:
            self._queue.finish(org_id=claimed.org_id, request_id=claimed.request_id, expected_version=claimed.version,
                              fencing_token=claimed.fencing_token)
            self._deny_routine_occurrence(claimed)
            return Processed(request_id=claimed.request_id, run_id=None, status="denied")
        scope_ref = self._services.prepare_execution_scope(
            org_id=claimed.org_id, requester_id=claimed.requester_id, agent_id=claimed.target_agent_id
        )
        coordinator = self._coordinator_for_agent(claimed.org_id, claimed.target_agent_id)
        run = coordinator.start_run(
            org_id=claimed.org_id,
            initiator_id=claimed.requester_id,
            objective=self._message_text(claimed.message_id),
            scope_ref=scope_ref,
            conversation_id=claimed.conversation_id,
            request_id=claimed.request_id,
            history=history,
            # Spec 025: gắn run vào request ngay khi tạo (trước lượt model đầu) để web mở được dòng hoạt động sớm.
            on_created=lambda created: self._queue.attach_run(claimed.request_id, created.run_id),
        )
        self._queue.attach_run(claimed.request_id, run.run_id)
        coordinator.dispatch_pending(run.run_id)
        status = self._runs_status(run.run_id)
        if status in {"succeeded", "failed", "cancelled"}:
            self._queue.finish(
                org_id=claimed.org_id, request_id=claimed.request_id, expected_version=claimed.version,
                fencing_token=claimed.fencing_token,
            )
            self._after_turn(claimed.request_id)
        return Processed(request_id=claimed.request_id, run_id=run.run_id, status=status)

    # --- Tóm tắt hội thoại (Spec 055 §7) ---

    def _history_budget(self, request_id: str):
        """Ngân sách history của lượt chạy lại từ state đầu (resume không checkpoint): không chờ tóm tắt ở đây."""
        if self._compaction is None:
            return None
        try:
            with self._engine.connect() as conn:
                row = conn.execute(select(turn_requests.c.org_id, turn_requests.c.conversation_id,
                                          turn_requests.c.target_agent_id)
                                   .where(turn_requests.c.request_id == request_id)).one()
            return self._compaction.budget(row.org_id, row.conversation_id, row.target_agent_id)
        except Exception:  # noqa: BLE001 — không tính được ngân sách: history theo trần cũ
            logger.warning("request %s: không tính được ngân sách history", request_id, exc_info=True)
            return None

    def _after_turn(self, request_id: str) -> None:
        """Lượt đã xong: dọn tài nguyên của cây run (Spec 031 §2, Q12) và xếp tóm tắt nền khi lượt kế tiếp vượt ngưỡng
        mềm. Lỗi chỉ log (lượt đã xong; job dọn định kỳ thử lại)."""
        if self._on_request_finished is not None:
            try:
                self._on_request_finished(request_id)
            except Exception:  # noqa: BLE001
                logger.exception("request %s: không dọn được sandbox của cây run", request_id)
        if self._compaction is None:
            return
        try:
            self._compaction.after_turn(request_id)
        except Exception:  # noqa: BLE001
            logger.exception("request %s: không xếp được tóm tắt hội thoại", request_id)

    @system_entry("worker: nhận job tóm tắt hội thoại của mọi org")
    def run_summary_jobs(self) -> int:
        """Vòng nền: chạy job tóm tắt tới giờ (0 khi tắt tóm tắt)."""
        return self._compaction.run_jobs() if self._compaction is not None else 0

    def _fail_history_too_long(self, claimed: ClaimedRequest) -> Processed:
        """History quá trần input thật của model và không tóm tắt được: request `failed` (`history_too_long`)."""
        from task_services.history_compaction import HISTORY_TOO_LONG
        processed = self._fail_request(claimed, HISTORY_TOO_LONG, "request.history_too_long")
        if processed.status == "failed":
            logger.error("request %s: history quá trần input của model, không tóm tắt được", claimed.request_id)
        return processed

    def _fail_request(self, claimed: ClaimedRequest, reason: str, message_key: str) -> Processed:
        """Request không chạy được trước khi có run: `failed` với `reason`, audit, thông báo cho requester, giải phóng
        slot — như dead letter, không có run."""
        with self._engine.begin() as conn:
            row = TurnQueue.lock_for_recovery(conn, claimed.request_id, token=claimed.fencing_token)
            if row is None:
                return Processed(request_id=claimed.request_id, run_id=None, status="abandoned")
            TurnQueue.fail_locked(conn, row.request_id, reason)
            conn.execute(update(routine_occurrences).where(routine_occurrences.c.org_id == row.org_id,
                routine_occurrences.c.request_id == row.request_id).values(status="failed"))
            append_audit(conn, org_id=row.org_id, actor_id=row.requester_id, event="worker.request_failed",
                         resource_type="request", resource_id=row.request_id, decision="failed",
                         agent_id=row.target_agent_id, reason_code=reason)
            notification_id = f"ntf:request-failed:{row.request_id}"
            sequence = next_notification_sequence(conn, row.org_id, row.requester_id)
            conn.execute(insert(notifications).values(
                notification_id=notification_id, org_id=row.org_id, recipient_id=row.requester_id,
                sequence=sequence, kind="request.failed", target_ref=row.conversation_id, source_agent_id=row.target_agent_id,
                summary=platform_message(message_key)))
            append_event(conn, org_id=row.org_id, aggregate_type="notification", aggregate_id=notification_id,
                         event_type="notification.created",
                         payload={"notification_id": notification_id, "sequence": sequence},
                         audience={"user_ids": [row.requester_id]}, correlation_id=row.request_id)
        return Processed(request_id=claimed.request_id, run_id=None, status="failed", reason=reason)

    def _agent_disabled(self, org_id: str, agent_id: str) -> bool:
        from template.repository import disabled_agent_ids
        with self._engine.connect() as conn:
            return agent_id in disabled_agent_ids(conn, org_id)

    def _authorized(self, context, action, resource_type, resource_id, payload_digest=None) -> bool:
        try:
            self._services.authorize(context, action, resource_type, resource_id, payload_digest=payload_digest)
        except Denied:  # gồm ApprovalRequired
            return False
        return True

    def _routine_allowed(self, claimed, context) -> bool:
        with self._engine.connect() as conn:
            occurrence = conn.execute(select(routine_occurrences.c.routine_id, routines.c.creator_id)
                .join(routines, and_(routines.c.org_id == routine_occurrences.c.org_id,
                    routines.c.routine_id == routine_occurrences.c.routine_id))
                .where(routine_occurrences.c.org_id == claimed.org_id,
                    routine_occurrences.c.request_id == claimed.request_id)).first()
        if occurrence is None:
            return True  # Ordinary human message; không phải scheduled/manual trigger.
        if occurrence.creator_id != claimed.requester_id:
            return False
        digest = proposal_content_digest(action="routine.trigger", recipient_ref="routine",
            canonical_payload={"routine_id": occurrence.routine_id})
        checks = [
            (Action.ROUTINE_TRIGGER, ResourceType.ROUTINE),
            (Action.CONVERSATION_WRITE, ResourceType.CONVERSATION),
        ]
        return all(self._authorized(context, action, resource_type, claimed.requester_id, digest)
                   for action, resource_type in checks)

    def _deny_routine_occurrence(self, claimed) -> None:
        with self._engine.begin() as conn:
            conn.execute(update(routine_occurrences).where(routine_occurrences.c.org_id == claimed.org_id,
                routine_occurrences.c.request_id == claimed.request_id).values(status="failed"))

    def _decided_waits(self) -> list[tuple[str, str, int, str, str | None, dict[str, Any] | None]]:
        """Run waiting_human mà proposal của đúng revision đó đã có decision."""
        statement = (
            select(
                runs.c.run_id,
                proposals.c.proposal_id,
                proposals.c.revision,
                decisions.c.choice,
                decisions.c.comment,
                decisions.c.payload,
            )
            .select_from(
                runs.join(
                    proposals,
                    and_(proposals.c.org_id == runs.c.org_id, proposals.c.run_id == runs.c.run_id),
                ).join(
                    decisions,
                    and_(
                        decisions.c.org_id == proposals.c.org_id,
                        decisions.c.proposal_id == proposals.c.proposal_id,
                        decisions.c.revision == proposals.c.revision,
                    ),
                )
            )
            # Một run có thể có nhiều proposal (duyệt giao việc cho người, rồi effect): chỉ decision
            # của đúng proposal run đang chờ mới resume run. Phòng thủ nhiều lớp (Spec 017 mục 3; API
            # đã kiểm ở `PlatformServices.decide`): wait đang mở phải đúng proposal/revision này
            # (`wait_id`/`wait_revision`) và người quyết định phải là `approver_ref` của proposal.
            .where(runs.c.status == "waiting_human", runs.c.wait_reason == "approval",
                   proposals.c.proposal_id == runs.c.proposal["proposal_id"].astext,
                   proposals.c.proposal_id == runs.c.wait_id,
                   proposals.c.revision == runs.c.wait_revision,
                   decisions.c.actor_id == proposals.c.approver_ref)
            .order_by(decisions.c.created_seq)
        )
        if self._org_id is not None:
            statement = statement.where(runs.c.org_id == self._org_id)
        with self._engine.connect() as conn:
            rows = conn.execute(statement).all()
        return [
            (row.run_id, row.proposal_id, row.revision, row.choice, row.comment, row.payload)
            for row in rows
            if self._current_revision(row.run_id) == row.revision
        ]

    def _current_revision(self, run_id: str) -> int | None:
        with self._engine.connect() as conn:
            proposal = conn.execute(select(runs.c.proposal).where(runs.c.run_id == run_id)).scalar()
        return proposal["revision"] if proposal else None

    def _release_request(self, run_id: str, status: str) -> None:
        if status not in {"succeeded", "failed", "cancelled"}:
            return
        with self._engine.connect() as conn:
            run = conn.execute(select(runs).where(runs.c.run_id == run_id)).one()
        # Approval/reply có thể thuộc coordinator con; queue vẫn thuộc request root.
        while run.parent_run_id is not None:
            with self._engine.connect() as conn:
                run = conn.execute(select(runs).where(runs.c.run_id == run.parent_run_id)).one()
        if run.status not in {"succeeded", "failed", "cancelled"} or run.request_id is None:
            return
        from persistence.schema import turn_requests

        with self._engine.connect() as conn:
            request = conn.execute(
                select(turn_requests).where(turn_requests.c.request_id == run.request_id)
            ).one()
        # Spec 044: trong lượt, chỉ giải phóng slot khi lượt còn giữ lease (worker cũ không nhả slot của lượt khác).
        fence = current_fence()
        token = fence.token if fence is not None and fence.request_id == run.request_id else None
        if self._queue.finish(org_id=run.org_id, request_id=run.request_id, expected_version=request.version,
                              fencing_token=token):
            self._after_turn(run.request_id)

    def _runs_status(self, run_id: str) -> str:
        with self._engine.connect() as conn:
            return conn.execute(select(runs.c.status).where(runs.c.run_id == run_id)).scalar_one()

    def _message_text(self, message_id: str) -> str:
        with self._engine.connect() as conn:
            return conn.execute(select(messages.c.text).where(messages.c.message_id == message_id)).scalar_one()
