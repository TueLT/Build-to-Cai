"""Chạy một ca eval qua API thật (Spec 123 §2) và đọc vết của nó.

Runner đóng vai requester và người duyệt bằng nhận diện người mẫu (`X-Dev-User`, chỉ khi `CAI_DEV_IDENTITY=1` trong môi
trường test/local, Spec 057), nên đi đúng đường người dùng: tạo hội thoại, gửi tin, chờ worker, duyệt/từ chối phiếu, trả lời
câu hỏi. Sau mỗi bước runner chờ request tới trạng thái nghỉ (xong, lỗi, hủy, hoặc run chờ người) khác trạng thái trước bước.
Vết đọc lại qua API: tin nhắn của agent, hoạt động của run (lời gọi tool, cả run con), phiếu duyệt và effect.
"""

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from evals.dataset import Case, Decide, Reply, Say
from evals.graders import ApprovalSeen, ToolCall, Trace

TERMINAL = {"finished": "finished", "failed": "failed", "cancelled": "cancelled"}
RUN_ENDED = {"failed", "cancelled"}
# Chờ provider (Spec 051) không phải chờ người: worker tự chạy tiếp, runner chờ tiếp.
RESTING_WAITS = {"approval", "input", "access", "paused"}
POLL_SECONDS = 0.3


class ApiFailure(RuntimeError):
    def __init__(self, method: str, path: str, status: int, body: str) -> None:
        super().__init__(f"{method} {path} → {status}: {body[:300]}")
        self.status = status


class EvalApi:
    """HTTP tới `/api/v1` của stack eval; mỗi lời gọi đổi trạng thái có Idempotency-Key riêng."""

    def __init__(self, base_url: str, *, timeout: float = 30, transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(base_url=base_url.rstrip("/") + "/api/v1", timeout=timeout, transport=transport)

    def close(self) -> None:
        self._http.close()

    def call(self, method: str, path: str, *, user: str, json: Any = None, params: dict[str, Any] | None = None) -> Any:
        headers = {"X-Dev-User": user}
        if method != "GET":
            headers["Idempotency-Key"] = uuid.uuid4().hex
        response = self._http.request(method, path, headers=headers, json=json, params=params)
        if response.status_code >= 400:
            raise ApiFailure(method, path, response.status_code, response.text)
        return response.json() if response.content else None

    def items(self, path: str, *, user: str, params: dict[str, Any] | None = None, limit: int = 20) -> list[dict]:
        """Đọc hết các trang (`next_cursor`), tối đa `limit` trang."""
        found: list[dict] = []
        cursor = None
        for _ in range(limit):
            page = self.call("GET", path, user=user, params={**(params or {}), **({"cursor": cursor} if cursor else {})})
            found.extend(page.get("items") or [])
            cursor = page.get("next_cursor")
            if not cursor:
                break
        return found


@dataclass
class _Rest:
    state: str
    request: dict[str, Any] | None
    run: dict[str, Any] | None

    def marker(self) -> tuple[Any, ...]:
        run = self.run or {}
        return (self.state, run.get("run_id"), run.get("wait_id"), run.get("wait_revision"), run.get("proposal_id"))


class TrialRunner:
    def __init__(self, api: EvalApi, *, step_timeout: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._api = api
        self._timeout = step_timeout
        self._clock = clock
        self._sleep = sleep

    def run(self, case: Case) -> Trace:
        """Chạy các bước của ca rồi đọc vết. Lỗi API giữa chừng được ghi vào `Trace.error` (lần chạy không đạt)."""
        api = self._api
        conversation = api.call("POST", "/conversations", user=case.requester,
                                json={"target_agent_id": case.agent})["conversation_id"]
        request_id: str | None = None
        request_ids: list[str] = []
        rest = _Rest("finished", None, None)
        proposals: dict[str, None] = {}
        error = None
        try:
            for step in case.steps:
                before = rest.marker()
                if isinstance(step, Say):
                    receipt = api.call("POST", f"/conversations/{conversation}/messages", user=case.requester,
                                       json={"text": step.say, "target_agent_id": case.agent})
                    request_id = receipt["request_id"]
                    request_ids.append(request_id)
                    before = None
                elif isinstance(step, Decide):
                    self._decide(case, rest, step)
                elif isinstance(step, Reply):
                    self._reply(case, rest, step)
                if request_id is None:
                    raise StepMismatch("ca phải bắt đầu bằng `say`")
                rest = self._wait(conversation, request_id, case.requester, before)
                if rest.run and rest.run.get("proposal_id") and rest.state == "waiting_approval":
                    proposals[rest.run["proposal_id"]] = None
                if rest.state == "timeout":
                    error = f"quá {self._timeout:.0f} giây chờ sau bước {type(step).__name__.lower()}"
                    break
        except (ApiFailure, StepMismatch) as exc:
            error = str(exc)
        trace = self._collect(case, conversation, request_ids, rest, list(proposals))
        trace.error = error
        self._cleanup(case, rest)
        return trace

    def _decide(self, case: Case, rest: _Rest, step: Decide) -> None:
        run = rest.run or {}
        if rest.state != "waiting_approval" or not run.get("proposal_id"):
            raise StepMismatch(f"bước decide nhưng request đang ở trạng thái {rest.state}")
        approval = self._api.call("GET", f"/approvals/{run['proposal_id']}", user=case.requester)
        # Người duyệt là approver của phiếu (thường là chính requester); runner đóng vai người đó.
        self._api.call("POST", f"/approvals/{run['proposal_id']}/decisions", user=approval["approver_ref"],
                       json={"proposal_revision": approval["revision"], "expected_version": approval["version"],
                             "choice": step.decide})

    def _reply(self, case: Case, rest: _Rest, step: Reply) -> None:
        run = rest.run or {}
        if rest.state != "waiting_input":
            raise StepMismatch(f"bước reply nhưng request đang ở trạng thái {rest.state}")
        self._api.call("POST", f"/runs/{run['run_id']}/replies", user=case.requester,
                       json={"wait_id": run["wait_id"], "wait_revision": run["wait_revision"], "text": step.reply})

    def _wait(self, conversation: str, request_id: str, user: str, before: tuple[Any, ...] | None) -> _Rest:
        deadline = self._clock() + self._timeout
        while True:
            rest = self._observe(conversation, request_id, user)
            if rest is not None and rest.marker() != before:
                return rest
            if self._clock() >= deadline:
                return _Rest("timeout", rest.request if rest else None, rest.run if rest else None)
            self._sleep(POLL_SECONDS)

    def _observe(self, conversation: str, request_id: str, user: str) -> _Rest | None:
        requests = self._api.items(f"/conversations/{conversation}/requests", user=user)
        request = next((item for item in requests if item["request_id"] == request_id), None)
        if request is None:
            return None
        run = self._api.call("GET", f"/runs/{request['run_id']}", user=user) if request.get("run_id") else None
        if request["status"] in TERMINAL:
            # Request `finished` chỉ nói lượt đã xong; run hỏng (provider từ chối khóa, hết hạn mức) là trạng thái thật.
            state = run["status"] if run and run.get("status") in RUN_ENDED else TERMINAL[request["status"]]
            return _Rest(state, request, run)
        if request.get("pause_state") == "paused":
            return _Rest("paused", request, run)
        if run and run.get("status") == "waiting_human" and run.get("wait_reason") in RESTING_WAITS:
            return _Rest(f"waiting_{run['wait_reason']}", request, run)
        return None

    def _collect(self, case: Case, conversation: str, request_ids: list[str], rest: _Rest,
                 proposal_ids: list[str]) -> Trace:
        api = self._api
        user = case.requester
        messages = api.items(f"/conversations/{conversation}/messages", user=user)
        agent_messages = [item for item in messages
                          if item.get("request_id") in request_ids and item.get("author_ref") != user
                          and (item.get("text") or "").strip()]
        requests = {item["request_id"]: item for item in api.items(f"/conversations/{conversation}/requests", user=user)}
        run_ids = [requests[rid]["run_id"] for rid in request_ids if requests.get(rid, {}).get("run_id")]
        calls: list[ToolCall] = []
        for run_id in run_ids:
            activity = api.call("GET", f"/runs/{run_id}/activity", user=user)
            calls.extend(ToolCall(tool_id=str(item.get("tool_id") or ""), args_preview=str(item.get("args_preview") or ""),
                                  status=str(item.get("status") or ""), run_id=str(item.get("run_id") or run_id))
                         for item in activity.get("items") or [] if item.get("kind") == "tool_call")
        approvals = [self._approval(user, proposal_id) for proposal_id in proposal_ids]
        last = requests.get(request_ids[-1]) if request_ids else None
        return Trace(state=rest.state, final_text=(agent_messages[-1].get("text") or "") if agent_messages else "",
                     agent_texts=[item.get("text") or "" for item in agent_messages], tool_calls=calls,
                     approvals=approvals, failure_code=(last or {}).get("failure_code"), run_ids=run_ids)

    def _approval(self, user: str, proposal_id: str) -> ApprovalSeen:
        approval = self._api.call("GET", f"/approvals/{proposal_id}", user=user)
        effect_status = None
        try:
            effect = self._api.call("GET", f"/approvals/{proposal_id}/effect", user=user,
                                    params={"revision": approval["revision"]})
            effect_status = effect.get("status")
        except ApiFailure as exc:
            if exc.status != 404:
                raise
        return ApprovalSeen(proposal_id=proposal_id, action=str(approval.get("action") or ""),
                            payload=approval.get("canonical_payload") or {}, status=str(approval.get("status") or ""),
                            effect_status=effect_status)

    def _cleanup(self, case: Case, rest: _Rest) -> None:
        """Ca dừng ở trạng thái chờ người: hủy request để không còn run treo trong DB eval (best effort)."""
        request = rest.request or {}
        if not rest.state.startswith("waiting_") or not request.get("request_id"):
            return
        try:
            self._api.call("POST", f"/requests/{request['request_id']}/cancel-waiting", user=case.requester,
                           json={"expected_version": request["version"]})
        except ApiFailure:
            pass


class StepMismatch(RuntimeError):
    """Bước của ca không áp được vào trạng thái hiện tại (ví dụ `decide` khi run không chờ duyệt)."""
