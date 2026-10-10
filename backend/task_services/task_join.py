"""Việc đang chạy của requester và `join_task` (Spec 062 §5).

- `running_tasks`: lượt đầu của run gốc thấy các việc khác của **chính requester** với **cùng agent gốc** còn `active`
  trong hội thoại (có số `#n`): số, tên việc (tiêu đề kế hoạch, chưa có thì dòng đầu tin yêu cầu), trạng thái và câu
  đang hỏi requester nếu có. Việc của người khác không vào (quyền theo requester).
- `join(run_id, n)`: tin mở request của run gốc thành câu trả lời của việc #n (run gốc của việc đang chờ requester
  `input`/`access`) hoặc điều hướng (còn lại), qua đúng service của `POST /runs/{id}/replies` / `POST /runs/{id}/guidance`
  dưới danh tính requester — membership + `request.reply` + audit như route; idempotent theo `join:<run_id>`.

Không cấp quyền mới, không đổi luật phân quyền; chỉ là đường tắt của requester vào việc của chính họ.
"""

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from harness.runtime.messages import platform_message
from persistence.plans import load_plans
from persistence.schema import messages, runs, turn_requests

# Tên việc trên thẻ ghim / running_tasks (Spec 062 §6: cắt ~60 ký tự).
TITLE_CHARS = 60
QUESTION_CHARS = 200
_LEADING_MENTIONS = re.compile(r"^(?:\s*@\S+)+\s*")


def _clip(text: str, limit: int) -> str:
    line = next((item.strip() for item in (text or "").splitlines() if item.strip()), "")
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def strip_mentions(text: str) -> str:
    """Bỏ các @nhắc đứng đầu tin ("@A01 ưu tiên ca sáng" → "ưu tiên ca sáng"); còn rỗng thì giữ nguyên tin."""
    stripped = _LEADING_MENTIONS.sub("", text or "").strip()
    return stripped or (text or "").strip()


@dataclass(frozen=True)
class RunningTask:
    number: int
    title: str
    request: Any
    root: Any | None
    # Câu run gốc đang hỏi requester (input/access); None = không chờ requester trả lời.
    question: str | None
    state: str

    def line(self) -> str:
        parts = [f"#{self.number}", self.title, self.state]
        if self.question:
            parts.append(f"đang hỏi requester: “{self.question}”")
        return " · ".join(part for part in parts if part)


class PgTaskJoin:
    """`TaskJoinPort` của graph trên PlatformServices (cùng service với route reply/guidance)."""

    def __init__(self, services: Any) -> None:
        self._services = services
        self._engine = services.engine

    def _request(self, conn, run_id: str) -> Any | None:
        run = conn.execute(select(runs.c.org_id, runs.c.request_id, runs.c.parent_run_id).where(
            runs.c.run_id == run_id)).one_or_none()
        if run is None or run.parent_run_id is not None or run.request_id is None:
            return None
        return conn.execute(select(turn_requests).where(
            turn_requests.c.org_id == run.org_id, turn_requests.c.request_id == run.request_id)).one_or_none()

    def _tasks(self, conn, request: Any) -> list[RunningTask]:
        rows = conn.execute(select(turn_requests).where(
            turn_requests.c.org_id == request.org_id, turn_requests.c.conversation_id == request.conversation_id,
            turn_requests.c.requester_id == request.requester_id,
            turn_requests.c.target_agent_id == request.target_agent_id, turn_requests.c.status == "active",
            turn_requests.c.task_number.is_not(None), turn_requests.c.request_id != request.request_id,
        ).order_by(turn_requests.c.task_number)).all()
        if not rows:
            return []
        run_ids = [row.run_id for row in rows if row.run_id]
        roots = {row.run_id: row for row in conn.execute(select(runs).where(runs.c.run_id.in_(run_ids)))} \
            if run_ids else {}
        plans = load_plans(conn, request.org_id, run_ids)
        texts = dict(conn.execute(select(messages.c.message_id, messages.c.text).where(
            messages.c.message_id.in_([row.message_id for row in rows]))).all())
        tasks = []
        for row in rows:
            root = roots.get(row.run_id)
            plan = plans.get(row.run_id)
            version = (plan.approved or plan.pending) if plan is not None else None
            title = _clip(version.title, TITLE_CHARS) if version is not None else _clip(
                strip_mentions(texts.get(row.message_id) or ""), TITLE_CHARS)
            question = None
            if (root is not None and root.status == "waiting_human" and root.wait_reason in {"input", "access"}
                    and root.wait_addressee is None):
                asked = conn.execute(select(messages.c.text).where(
                    messages.c.message_id == f"msg:{root.run_id}:wait:{root.wait_id}:{root.wait_revision}"
                )).scalar_one_or_none()
                question = _clip(asked or "", QUESTION_CHARS) or None
            tasks.append(RunningTask(number=row.task_number, title=title, request=row, root=root, question=question,
                                     state=_state(root, row)))
        return tasks

    def running_tasks(self, run_id: str) -> list[str]:
        with self._engine.connect() as conn:
            request = self._request(conn, run_id)
            if request is None or request.task_number is None:
                return []
            return [task.line() for task in self._tasks(conn, request)]

    def _task(self, run_id: str, number: int) -> tuple[Any, RunningTask | None, str]:
        with self._engine.connect() as conn:
            request = self._request(conn, run_id)
            if request is None:
                return None, None, ""
            task = next((item for item in self._tasks(conn, request) if item.number == number), None)
            text = conn.execute(select(messages.c.text).where(
                messages.c.message_id == request.message_id)).scalar_one_or_none() or ""
        return request, task, text

    def problem(self, run_id: str, task_number: int) -> str | None:
        _, task, _ = self._task(run_id, task_number)
        if task is None or task.root is None:
            return platform_message("join.unknown_task", number=str(task_number))
        return None

    def join(self, run_id: str, task_number: int) -> dict[str, Any]:
        request, task, text = self._task(run_id, task_number)
        if request is None or task is None or task.root is None:
            raise LookupError(f"#{task_number} không phải việc đang chạy của requester")
        body = strip_mentions(text)
        key = f"join:{run_id}"
        if task.question is not None:
            self._services.reply_to_run(request.requester_id, run_id=task.root.run_id, wait_id=task.root.wait_id,
                                        wait_revision=task.root.wait_revision, text=body, idempotency_key=key)
            mode = "reply"
        else:
            self._services.guide_run(request.requester_id, run_id=task.root.run_id, text=body,
                                     expected_version=task.request.version, idempotency_key=key)
            mode = "guidance"
        return {"number": task.number, "title": task.title, "mode": mode, "request_id": task.request.request_id}


def _state(root: Any | None, request: Any) -> str:
    """Trạng thái đọc được của việc (chỉ để model nhận ra việc; không phải quyết định)."""
    if root is None:
        return "đang bắt đầu"
    if request.pause_requested_at is not None:
        return "tạm dừng"
    if root.status == "waiting_human":
        return {"approval": "chờ duyệt", "input": "chờ trả lời", "access": "chờ quyền"}.get(root.wait_reason or "",
                                                                                          "chờ người")
    return "đang làm"
