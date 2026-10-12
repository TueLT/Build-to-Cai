"""Trao đổi giữa agent (Spec 037): chỉ đọc với con người, suy ra từ assignment giao cho agent.

Một trao đổi = một assignment `assignee_kind = 'agent'` (run cha → run con), `thread_id` = `assignment_id`. Không có
bảng riêng: hội thoại của người chứa run cha là nơi trao đổi thuộc về (sidebar, quyền), agent hai bên là agent của run
cha và agent đích, trạng thái lấy từ run con. Nội dung là bản hiển thị, không phải bộ nhớ của model:

- việc giao (objective) đọc từ assignment (Spec 055: tin giao việc `delegation` cũng có nhưng không lặp lại ở đây);
- tin giữa agent (Spec 055 §2: câu tiến độ và kết quả cuối của run con, hỏi/đáp con ↔ cha, điều hướng) là message của
  hội thoại người, gắn `messages.thread_id` = việc; không bao giờ vào history của model (`history_for_request` lọc
  `thread_id IS NULL`; agent gốc nhận kết quả qua `ChildResult`). Phòng (`GET …/messages`) cũng trả các tin này;
- câu hỏi/duyệt của run con và câu người trả lời vẫn ở hội thoại chính, được nhắc lại ở đây (chỉ xem);
- việc run con giao tiếp (agent cháu, người) hiện thành mục trỏ sang trao đổi con / task.

Quyền: ai đọc được hội thoại chứa run cha (thành viên + `conversation.read`, qua `PlatformServices.authorize`, có
audit) thì đọc được mọi trao đổi của nó; nội dung dựa trên nguồn viewer không còn `source.read` bị ẩn như history.
Con người không gửi tin vào trao đổi: route gửi luôn trả 409 `agent_thread_read_only` sau khi kiểm quyền đọc.
"""

from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import aliased

from harness.runtime.source_views import fill_view_defaults
from persistence.message_kinds import published_message_kind
from persistence.schema import assignments, messages, proposals, runs, turn_requests
from task_services.message_sources import source_ref_dicts
from task_services.platform import NotFound
from task_services.plans import step_refs_for

OBJECTIVE_PREVIEW_CHARS = 160

# Thứ tự hiển thị khi hai mục cùng thời điểm: việc giao luôn đứng đầu.
_ITEM_RANK = {"handoff": 0, "delegation": 1, "human_task": 1, "progress": 2, "ask_parent": 2, "answer_child": 3,
              "guidance": 3, "question": 2, "approval": 2, "reply": 3, "result": 4, "failure": 5}
# Spec 055 §2: tin giữa agent giữ loại của chính nó (không đổi thành `reply` dù tác giả không phải agent con).
_DIALOGUE_KINDS = {"progress", "ask_parent", "answer_child", "guidance"}


def thread_status(assignment_status: str, result: dict[str, Any] | None, child_status: str | None) -> str:
    """`working` | `waiting_human` | `waiting_parent` | `done` | `partial` | `failed`.

    `partial` khi kết quả con có `partial` (Spec 036: run `succeeded` nhưng dừng sớm vì budget). `waiting_parent` (Spec
    055 §5): agent nhận việc đang hỏi agent giao việc.
    """
    if child_status == "waiting_human":
        return "waiting_human"
    if child_status == "waiting_parent":
        return "waiting_parent"
    if child_status in {"failed", "cancelled"}:
        return "failed"
    if result is not None:
        if result.get("status") in {"failed", "cancelled"}:
            return "failed"
        return "partial" if result.get("partial") else "done"
    if child_status == "succeeded":
        return "done"
    return "working"


_TERMINAL_RUN = {"succeeded", "failed", "cancelled"}


def current_holder(status: str, wait_reason: str | None, child_status: str | None, parent_status: str | None, *,
                   from_agent: str, to_agent: str, requester: str | None, approver: str | None
                   ) -> tuple[str, str | None]:
    """Trao đổi "đang ở chỗ ai" (Spec 037 Q37.2), suy ra từ trạng thái sẵn có, không phải khái niệm mới.

    Trả (`with_state`, `with_ref`): `working`/`delegating` (agent con đang làm / đang chờ việc nó giao tiếp),
    `answer` (chờ requester trả lời câu hỏi), `approval` (chờ người duyệt), `synthesizing` (đã có kết quả, agent cha
    chưa xong), `done`, `stopped` (lỗi/hủy và agent cha đã xong).
    """
    if status == "waiting_human":
        if wait_reason == "approval":
            return "approval", approver
        return "answer", requester
    if status == "waiting_parent":
        return "parent_answer", from_agent  # Spec 055 §5: chờ agent giao việc trả lời
    if status in {"done", "partial", "failed"}:
        if parent_status is not None and parent_status not in _TERMINAL_RUN:
            return "synthesizing", from_agent
        return ("stopped" if status == "failed" else "done"), None
    if child_status == "waiting_children":
        return "delegating", to_agent
    return "working", to_agent


def _preview(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= OBJECTIVE_PREVIEW_CHARS else text[: OBJECTIVE_PREVIEW_CHARS - 1].rstrip() + "…"


class AgentThreadServices:
    def __init__(self, services: Any) -> None:
        self._services = services

    # --- Đọc ---

    def list_for_conversation(self, verified_user_id: str, conversation_id: str) -> list[dict[str, Any]]:
        """Mọi trao đổi của hội thoại (mọi cấp, theo thứ tự giao việc); lồng nhau qua `parent_thread_id`."""
        context = self._services.viewer(verified_user_id)
        # Spec 059: một lô kiểm quyền cho cả request (conversation.read + source.read của kết quả).
        with self._services.authorization_batch(context):
            self._services._read_conversation(context, verified_user_id, conversation_id)
            with self._services.engine.connect() as conn:
                return self._summaries(conn, context, conversation_id)

    def get(self, verified_user_id: str, conversation_id: str, thread_id: str) -> dict[str, Any]:
        """Trao đổi + bản ghi theo thời gian; 404 khi trao đổi không thuộc hội thoại này."""
        context = self._services.viewer(verified_user_id)
        with self._services.authorization_batch(context):  # Spec 059
            return self._get(context, verified_user_id, conversation_id, thread_id)

    def _get(self, context: Any, verified_user_id: str, conversation_id: str, thread_id: str) -> dict[str, Any]:
        self._services._read_conversation(context, verified_user_id, conversation_id)
        with self._services.engine.connect() as conn:
            summaries = self._summaries(conn, context, conversation_id)
            thread = next((item for item in summaries if item["thread_id"] == thread_id), None)
            if thread is None:
                raise NotFound(thread_id)
            rows = self._thread_messages(conn, context.org_id, conversation_id, thread)
            child = None
            if thread["child_run_id"]:
                child = conn.execute(select(runs.c.status, runs.c.failure, runs.c.updated_at).where(
                    runs.c.org_id == context.org_id, runs.c.run_id == thread["child_run_id"])).one_or_none()
            result = conn.execute(select(assignments.c.result).where(
                assignments.c.org_id == context.org_id,
                assignments.c.assignment_id == thread_id)).scalar_one()
            objective = conn.execute(select(assignments.c.objective).where(
                assignments.c.org_id == context.org_id,
                assignments.c.assignment_id == thread_id)).scalar_one()
            sub_assignments = [] if not thread["child_run_id"] else conn.execute(
                select(assignments.c.assignment_id, assignments.c.target_agent_id, assignments.c.objective,
                       assignments.c.assignee_kind, assignments.c.task_id, assignments.c.created_at)
                .where(assignments.c.org_id == context.org_id,
                       assignments.c.parent_run_id == thread["child_run_id"])
                .order_by(assignments.c.created_seq)).all()
        # Spec 040: nguồn agent con thu thập (lineage trong kết quả con) hiện ở đây, gắn vào kết quả cuối của nó; hội
        # thoại chính chỉ còn nguồn agent gốc tự dẫn. Kiểm quyền nguồn như history (thiếu quyền thì ẩn cả kết quả).
        lineage = list(source_ref_dicts(result).values()) if result else []
        final = next((row for row in rows if thread["child_run_id"]
                      and row["message_id"] == f"msg:{thread['child_run_id']}:final"), None)
        if final is not None and lineage:
            # Bản trong message (có tiêu đề/loại/`derived_from`, sửa đổi Spec 050) thắng bản lineage thô cùng source_id.
            merged: dict[str, dict[str, Any]] = {}
            for source in [*(final.get("source_refs") or []), *fill_view_defaults(lineage)]:
                merged.setdefault(source["source_id"], source)
            final["source_refs"] = list(merged.values())
        self._services.redact_unreadable_sources(context, rows)
        from task_services.files import FileServices, attachment_views
        attachment_views(FileServices(self._services).files, context.org_id, rows)

        items: list[dict[str, Any]] = [self._item(
            f"{thread_id}:handoff", "handoff", thread["from_agent_ref"], objective, thread["created_at"],
            to_agent_ref=thread["to_agent_ref"])]
        for row in rows:
            kind = published_message_kind(row["message_id"], row["run_id"])
            if kind == "delegation":
                continue  # Spec 055: việc giao đã là mục `handoff` (objective đầy đủ từ assignment)
            if kind == "auto_approval":
                continue  # Spec 054 §7: mục "Đã tự duyệt" chỉ ở dòng thời gian của hội thoại chính
            to_agent_ref = None
            if kind in {"ask_parent", "answer_child"}:
                # Spec 055 §5: câu hỏi của con (gửi @cha) / câu trả lời của cha (gửi @con) giữ nguyên loại.
                to_agent_ref = thread["from_agent_ref"] if kind == "ask_parent" else thread["to_agent_ref"]
            elif kind == "guidance" and row["author_ref"] == thread["from_agent_ref"]:
                # Spec 066 §4: agent giao việc nhắn vào việc (`task_message`) — "A01 → @A02 …".
                to_agent_ref = thread["to_agent_ref"]
            elif kind not in _DIALOGUE_KINDS and (row["author_ref"] != thread["to_agent_ref"] or kind == "message"):
                kind = "reply"  # câu người trả lời agent con (gửi ở hội thoại chính)
            items.append(self._item(
                row["message_id"], kind, row["author_ref"], row["text"], row["created_at"],
                message_id=row["message_id"], source_refs=row.get("source_refs") or [],
                attachments=row.get("attachments") or [], in_main_conversation=row["thread_id"] is None,
                report=row.get("report"), to_agent_ref=to_agent_ref))
        for sub in sub_assignments:
            is_agent = sub.assignee_kind == "agent"
            items.append(self._item(
                f"{sub.assignment_id}:delegation", "delegation" if is_agent else "human_task", thread["to_agent_ref"],
                sub.objective, sub.created_at, to_agent_ref=sub.target_agent_id,
                sub_thread_id=sub.assignment_id if is_agent else None, task_id=None if is_agent else sub.task_id))
        if thread["status"] == "failed":
            failure = (child.failure if child is not None else None) or (result or {}).get("failure") or {}
            # Run con lỗi không có kết quả cuối: nguồn nó đã thu thập gắn vào mục lỗi (chỉ nguồn viewer còn đọc được).
            failure_sources = [] if final is not None else self._readable(context, lineage)
            items.append(self._item(
                f"{thread_id}:failure", "failure", thread["to_agent_ref"], failure.get("message"),
                child.updated_at if child is not None else thread["updated_at"],
                failure_code=failure.get("code") or (child.status if child is not None else None),
                source_refs=failure_sources))
        items.sort(key=lambda item: (item["created_at"], _ITEM_RANK[item["kind"]]))
        # Việc giao luôn mở đầu bản ghi (đồng hồ DB giữa hai connection có thể lùi).
        items.sort(key=lambda item: item["kind"] != "handoff")
        return {**thread, "objective": objective, "items": items}

    def reject_post(self, verified_user_id: str, conversation_id: str, thread_id: str) -> None:
        """Con người không gửi tin vào trao đổi giữa agent: kiểm quyền đọc (403/404 như GET) rồi 409."""
        from api.errors import ApiError

        self.get(verified_user_id, conversation_id, thread_id)
        raise ApiError(409, "agent_thread_read_only",
                       "Trao đổi giữa agent chỉ để xem; trả lời câu hỏi của agent trong hội thoại chính.")

    # --- Nội bộ ---

    def _readable(self, context: Any, sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Nguồn viewer còn `source.read` (kiểm có audit như history)."""
        rows = [{"source_refs": [source]} for source in sources]
        self._services.redact_unreadable_sources(context, rows)
        return [row["source_refs"][0] for row in rows if row["source_refs"]]

    @staticmethod
    def _item(item_id: str, kind: str, author_ref: str, text: str | None, created_at: Any, **fields: Any) -> dict:
        return {"item_id": item_id, "kind": kind, "author_ref": author_ref, "text": text, "created_at": created_at,
                "message_id": None, "source_refs": [], "attachments": [], "in_main_conversation": False,
                "to_agent_ref": None, "sub_thread_id": None, "task_id": None, "failure_code": None, "report": None,
                **fields}

    def _summaries(self, conn, context: Any, conversation_id: str) -> list[dict[str, Any]]:
        org_id = context.org_id
        parent, child = aliased(runs), aliased(runs)
        rows = conn.execute(
            select(assignments.c.assignment_id, assignments.c.parent_run_id, assignments.c.child_run_id,
                   assignments.c.delegation_key, assignments.c.target_agent_id, assignments.c.objective, assignments.c.status,
                   assignments.c.result, assignments.c.created_at, assignments.c.updated_at,
                   assignments.c.created_seq, assignments.c.reference_assignment_ids, assignments.c.thread_root_id,
                   parent.c.agent_id.label("parent_agent_id"), parent.c.request_id.label("parent_request_id"),
                   parent.c.initiator_id.label("parent_initiator_id"),
                   parent.c.status.label("parent_status"),
                   child.c.status.label("child_status"), child.c.wait_reason.label("child_wait_reason"),
                   child.c.wait_id.label("child_wait_id"), child.c.wait_revision.label("child_wait_revision"),
                   child.c.initiator_id.label("child_initiator_id"),
                   child.c.updated_at.label("child_updated_at"))
            .select_from(assignments
                         .join(parent, (parent.c.org_id == assignments.c.org_id)
                               & (parent.c.run_id == assignments.c.parent_run_id))
                         .outerjoin(child, (child.c.org_id == assignments.c.org_id)
                                    & (child.c.run_id == assignments.c.child_run_id)))
            .where(assignments.c.org_id == org_id, assignments.c.assignee_kind == "agent",
                   parent.c.conversation_id == conversation_id)
            .order_by(assignments.c.created_seq)
        ).all()
        by_child = {row.child_run_id: row for row in rows if row.child_run_id}
        child_runs = list(by_child)
        # Spec 042: việc giao theo kế hoạch đã duyệt của run cha → bước kế hoạch (thẻ giao việc trỏ tới bước).
        step_refs = step_refs_for(conn, org_id, {row.parent_run_id for row in rows}) if rows else {}
        activity: dict[str, tuple[int, Any]] = {}
        results: dict[str, dict[str, Any]] = {}
        approvers: dict[str, str] = {}
        if rows:
            # Trích đoạn kết quả cho bảng tiến độ (Q37.4); nguồn viewer không còn đọc được thì ẩn như history.
            finals = [dict(row._mapping) for row in conn.execute(
                select(messages.c.message_id, messages.c.thread_id, messages.c.text, messages.c.source_refs).where(
                    messages.c.org_id == org_id, messages.c.conversation_id == conversation_id,
                    messages.c.message_id.in_([f"msg:{run}:final" for run in child_runs]),
                    messages.c.thread_id.is_not(None)))]
            original = {row["message_id"]: row["text"] for row in finals}
            self._services.redact_unreadable_sources(context, finals)
            results = {row["thread_id"]: row for row in finals if row["text"] == original[row["message_id"]]}
            for row in rows:
                if row.child_status == "waiting_human" and row.child_wait_reason == "approval" and row.child_wait_id:
                    approver = conn.execute(select(proposals.c.approver_ref).where(
                        proposals.c.org_id == org_id, proposals.c.proposal_id == row.child_wait_id,
                        proposals.c.revision == row.child_wait_revision)).scalar_one_or_none()
                    if approver:
                        approvers[row.assignment_id] = approver
            message_rows = conn.execute(
                select(messages.c.thread_id, messages.c.run_id, messages.c.created_at).where(
                    messages.c.org_id == org_id, messages.c.conversation_id == conversation_id,
                    or_(messages.c.thread_id.is_not(None), messages.c.run_id.in_(child_runs)))
            ).all()
            for message in message_rows:
                owner = message.thread_id or by_child[message.run_id].assignment_id
                count, latest = activity.get(owner, (0, None))
                activity[owner] = (count + 1, max(latest, message.created_at) if latest else message.created_at)
        # Spec 055 §3: requester của request chứa cây run (chip "cho <Người>").
        request_ids = {row.parent_request_id for row in rows if row.parent_request_id}
        requesters = dict(conn.execute(select(turn_requests.c.request_id, turn_requests.c.requester_id).where(
            turn_requests.c.org_id == org_id, turn_requests.c.request_id.in_(request_ids))).all()) if request_ids else {}
        result = []
        for row in rows:
            # Leo lên tới run gốc: trao đổi cha, độ sâu và request của lượt.
            depth, cursor, request_id, root_run_id = 0, row.parent_run_id, row.parent_request_id, row.parent_run_id
            seen = {row.assignment_id}
            while cursor in by_child and by_child[cursor].assignment_id not in seen:
                above = by_child[cursor]
                seen.add(above.assignment_id)
                depth += 1
                request_id, root_run_id, cursor = above.parent_request_id, above.parent_run_id, above.parent_run_id
            parent_thread = by_child.get(row.parent_run_id)
            count, latest = activity.get(row.assignment_id, (0, None))
            updated = max(value for value in (row.updated_at, row.child_updated_at, latest) if value is not None)
            # Spec 051: run con chờ provider vẫn đang làm (không phải chờ người).
            child_status = ("running" if row.child_status == "waiting_human"
                            and row.child_wait_reason == "provider_backoff" else row.child_status)
            status = thread_status(row.status, row.result, child_status)
            wait_reason = row.child_wait_reason if status == "waiting_human" else None
            with_state, with_ref = current_holder(
                status, wait_reason, row.child_status, row.parent_status, from_agent=row.parent_agent_id,
                to_agent=row.target_agent_id, requester=row.child_initiator_id,
                approver=approvers.get(row.assignment_id))
            final = results.get(row.assignment_id)
            result.append({
                "thread_id": row.assignment_id, "conversation_id": conversation_id,
                "parent_thread_id": parent_thread.assignment_id if parent_thread is not None else None,
                "depth": depth, "root_run_id": root_run_id, "request_id": request_id,
                "parent_run_id": row.parent_run_id, "child_run_id": row.child_run_id,
                "from_agent_ref": row.parent_agent_id, "to_agent_ref": row.target_agent_id,
                "objective_preview": _preview(row.objective), "status": status,
                "wait_reason": wait_reason, "with_state": with_state, "with_ref": with_ref,
                "result_preview": _preview(final["text"]) if final and final.get("text") else None,
                "message_count": count, "created_at": row.created_at, "updated_at": updated,
                "created_seq": row.created_seq,
                "plan_step": step_refs.get((row.parent_run_id, row.delegation_key)),
                "requester_ref": requesters.get(request_id) or row.parent_initiator_id,
                "reference_assignment_ids": list(row.reference_assignment_ids or []),
                "thread_root_id": row.thread_root_id,
            })
        return result

    @staticmethod
    def _thread_messages(conn, org_id: str, conversation_id: str, thread: dict[str, Any]) -> list[dict[str, Any]]:
        condition = messages.c.thread_id == thread["thread_id"]
        if thread["child_run_id"]:
            # Câu hỏi/duyệt của run con và câu người trả lời (ở hội thoại chính); tin của run con thuộc việc nó giao
            # tiếp (Spec 055: giao việc, trả lời con) nằm ở việc lồng, không ở đây.
            condition = or_(condition, (messages.c.run_id == thread["child_run_id"]) & messages.c.thread_id.is_(None))
        rows = conn.execute(select(messages).where(
            messages.c.org_id == org_id, messages.c.conversation_id == conversation_id, condition,
        ).order_by(messages.c.sequence)).all()
        return [dict(row._mapping) for row in rows]
