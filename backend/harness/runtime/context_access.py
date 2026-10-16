"""Kiểm lại context bền trước mỗi model call; checkpoint không phải quyền truy cập."""
import logging

from sqlalchemy import select

from domain.sources import sandbox_locator_inputs
from governance.auth.actions import Action, ResourceType
from harness.runtime.messages import platform_message
from harness.runtime.types import HistoryMessage, HumanRequestOutcome
from persistence.schema import runs
from task_services.platform import Denied

ACCESS_QUESTION = ("Việc này đang thiếu quyền truy cập một nguồn cần thiết. Hãy nhờ quản trị viên của tổ chức cấp quyền; sau khi "
                   "được cấp, trả lời tại đây để kiểm tra lại. Phản hồi này không tự cấp quyền.")

logger = logging.getLogger("cai.context")


class AuthorizedContextModel:
    def __init__(self, model, services):
        self.model = model
        self.services = services

    def decide(self, context):
        try:
            context = self.check(context)
        except Denied as denied:
            refs = [denied.resource] if getattr(denied, "resource", None) else []
            return HumanRequestOutcome(wait_reason="access", question=ACCESS_QUESTION, access_refs=refs)
        return self.model.decide(context)

    def check(self, context):
        """Kiểm quyền mọi nội dung lấy từ nguồn trong context; trả context được đưa cho model.

        Message history (lượt trước của hội thoại) có nguồn không còn đọc được bị thay bằng một ghi chú ngắn thay vì
        làm run chờ quyền: history là tham khảo, reply không gỡ được deny đó (B-1, audit 01/10/2026). Nội dung của
        chính run (kết quả tool/con, corpus, đính kèm) bị deny vẫn dừng run chờ quyền như trước.
        """
        with self.services.engine.connect() as conn:
            row = conn.execute(select(runs.c.org_id, runs.c.agent_id, runs.c.conversation_id).where(
                runs.c.run_id == context.run_id)).one_or_none()
        if row is None or row.agent_id != context.agent_id:
            raise Denied("context_invalid")
        execution = self.services.run_context(row.org_id, context.run_id)
        if execution is None or execution.execution_scope_ref != context.scope_ref:
            raise Denied("context_invalid")
        viewer = self.services.viewer(execution.initiator_user_id, execution.org_id)
        if viewer.org_id != execution.org_id:
            raise Denied("context_invalid")

        # Mọi source-derived content đều cần requester còn quyền nguồn.
        source_ids = set()
        def collect(value):
            if isinstance(value, dict):
                if isinstance(value.get("source_id"), str):
                    source_ids.add(value["source_id"])
                for key, child in value.items():
                    if key == "source_refs" and isinstance(child, list):
                        source_ids.update(item for item in child if isinstance(item, str))
                    collect(child)
            elif isinstance(value, list):
                for child in value:
                    collect(child)
        # Spec 043/046: `native_calls` chỉ là call_id → vị trí kết quả, `transcript` là input lượt trước dựng từ chính các
        # field của context (kết quả của run vẫn nằm trong tool_results/metrics/knowledge và được kiểm ở đây). Nguồn bị
        # thu quyền làm run dừng chờ quyền trước khi transcript được gửi lại. Spec 050: `source_handles` là map handle của
        # lớp view (gán sau bước kiểm này), không phải nguồn.
        collect(context.model_dump(mode="json", exclude={"history", "native_calls", "transcript", "source_handles"}))
        for source_id in sorted(source_ids):
            self.services.authorize(viewer, Action.SOURCE_READ, ResourceType.SOURCE, source_id)

        # Tool capability của agent và scope vẫn phải còn hiệu lực khi dùng lại kết quả.
        metrics = list(context.metrics_results)
        knowledge = list(context.knowledge_results)
        tools = list(context.tool_results)
        uncited = []
        for child in context.child_results.values():
            metrics.extend(child.metrics_results)
            knowledge.extend(child.knowledge_results)
            tools.extend(child.tool_results)
            uncited.extend(child.uncited_sources)
        # Spec 050 §7: nguồn chưa cite của nhánh con (view chỉ còn handle) vẫn được kiểm như evidence của nó.
        for ref in uncited:
            self.services.authorize(execution, Action.SOURCE_READ, ResourceType.SOURCE, ref.source_id)
            if ref.provider == "sandbox":
                for source_id in sandbox_locator_inputs(ref.locator):
                    self.services.authorize(execution, Action.SOURCE_READ, ResourceType.SOURCE, source_id)
        # Kết quả tool connector: source_id theo lần gọi, quyền kiểm trên nguồn của tool (domain.sources).
        for result in tools:
            for item in result.evidence:
                self.services.authorize(execution, Action.SOURCE_READ, ResourceType.SOURCE, item.source_ref.source_id)
                # Lần chạy code trong sandbox (Spec 024): kết quả suy ra từ file của run, nên nguồn tạo ra từng file
                # đầu vào cũng phải còn quyền đọc.
                if item.source_ref.provider == "sandbox":
                    for source_id in sandbox_locator_inputs(item.source_ref.locator):
                        self.services.authorize(execution, Action.SOURCE_READ, ResourceType.SOURCE, source_id)
        for result in metrics:
            for ref in result.source_refs:
                self.services.authorize(execution, Action.SOURCE_READ, ResourceType.SOURCE, ref.source_id)
        for result in knowledge:
            if result.evidence and not result.corpus_refs:
                raise Denied("context_provenance_missing")
            for corpus in result.corpus_refs:
                self.services.authorize(execution, Action.KNOWLEDGE_RETRIEVE, ResourceType.KNOWLEDGE, corpus)
        return self._readable_history(context, execution, row.conversation_id)

    def _readable_history(self, context, execution, conversation_id):
        """History với nguồn kiểm ở mức hội thoại (`PlatformServices.authorize_history_source`, có audit); message có
        nguồn bị deny (file đã xóa, mất `conversation.read`, mất quyền nguồn) được thay bằng ghi chú, không có nội dung."""
        history, dropped = [], 0
        for message in context.history:
            try:
                for ref in message.source_refs:
                    self.services.authorize_history_source(execution, ref.source_id, conversation_id=conversation_id)
            except Denied:
                dropped += 1
                history.append(HistoryMessage(author_ref=message.author_ref,
                                              text=platform_message("history.source_unavailable")))
                continue
            history.append(message)
        if not dropped:
            return context
        logger.info("run %s: lược %s message history có nguồn không còn đọc được", context.run_id, dropped)
        return context.model_copy(update={"history": history})
