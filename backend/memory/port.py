"""Port tool built-in `memory` (F16): gate quyền + gọi `MemoryService`, trả `ToolCallResult`.

Thứ tự mỗi lần gọi (như FileReader của `files_read`): resolve org của run theo `scope_ref` → kiểm
`source.read` trên resource `memory` qua `PlatformServices.authorize` (requester ∩ agent ∩ scope, có
audit — grant sinh từ binding `memory` của agent trong Template) → chạy lệnh. Deny → `status="denied"`
(graph chuyển run sang chờ quyền); lỗi nghiệp vụ (path sai, thiếu file, vượt trần) → `status="error"`
kèm thông điệp cho model sửa.

Lệnh đọc/ghi nội dung file đều kèm evidence của revision vừa thấy/ghi (nguồn `memory:<path>@<revision>`)
nên model cite được; lệnh không có file (listing, delete, rename) trả văn bản qua `limitations`.

Spec 063 §3 (C6): requester của run (`runs.initiator_id`; run con giữ initiator của run gốc, run của routine là người tạo
routine) là chủ kho riêng `/memories/user/…`. Nội dung kho riêng **không** thành evidence/nguồn cite (không lộ qua nguồn
của câu trả lời, kể cả trong phòng): trả qua `limitations` như văn bản.
"""

import hashlib
from datetime import UTC, datetime

from sqlalchemy import select

from domain.sources import MEMORY_TOOL_ID, memory_source_id
from harness.runtime.types import Evidence, SourceRef, ToolCallError, ToolCallResult
from memory.model import MemoryCommand, MemorySettings
from memory.service import MemoryService
from persistence.schema import runs

_TOOL_ERROR_CODES = {"tool_error"}


def _run_of_scope(engine, scope_ref: str):
    """(org, requester) của run theo `execution_scope_ref`; None khi scope không trỏ tới run nào (fail closed)."""
    with engine.connect() as conn:
        return conn.execute(select(runs.c.org_id, runs.c.initiator_id)
                            .where(runs.c.execution_scope_ref == scope_ref)).first()


class MemoryToolPort:
    """`MemoryPort` của graph; một instance dùng chung các run (stateless)."""

    def __init__(self, engine, guard, service: MemoryService | None = None,
                 settings: MemorySettings | None = None) -> None:
        self._engine = engine
        self._guard = guard
        self._service = service or MemoryService(settings)
        self._settings = settings or MemorySettings()

    def run(self, command: MemoryCommand, *, run_id: str, agent_id: str, scope_ref: str,
            call_id: str) -> ToolCallResult:
        def result(status: str, *, error: ToolCallError | None = None, evidence=None,
                   limitations: list[str] | None = None, truncated: bool = False) -> ToolCallResult:
            return ToolCallResult(tool_id=MEMORY_TOOL_ID, call_id=call_id, status=status,  # type: ignore[arg-type]
                                  error=error, evidence=evidence or [], limitations=limitations or [],
                                  truncated=truncated)

        def denied() -> ToolCallResult:
            return result("denied")

        run = _run_of_scope(self._engine, scope_ref)
        if run is None:
            return denied()
        org_id = run.org_id
        if not self._guard.permits(scope_ref, "source.read", "source", MEMORY_TOOL_ID):
            return denied()
        outcome = self._service.execute(self._engine, org_id, agent_id, command, run_id=run_id,
                                        principal_id=run.initiator_id)
        if outcome.is_error:
            code = "tool_error" if outcome.code in _TOOL_ERROR_CODES else "invalid_args"
            return result("error", error=ToolCallError(code=code, message=outcome.text))
        evidence: list[Evidence] = []
        truncated = False
        if outcome.owner:  # kho riêng của requester: văn bản, không phải nguồn cite
            return result("ok", limitations=[outcome.text])
        if outcome.content is not None and outcome.path and outcome.revision:
            excerpt, truncated = outcome.content, False
            if len(excerpt) > self._settings.view_max_chars:
                excerpt, truncated = excerpt[:self._settings.view_max_chars], True
            source_id = memory_source_id(outcome.path, outcome.revision)
            evidence = [Evidence(
                evidence_id=f"{call_id}:0",
                source_ref=SourceRef(
                    source_id=source_id, connection_ref=f"memory:{agent_id}", provider="memory",
                    locator=f"memory://{outcome.path}", source_version=f"rev:{outcome.revision}",
                    content_hash=f"sha256:{hashlib.sha256(outcome.content.encode()).hexdigest()}",
                    citation_ref=source_id, synthetic=False, access_ref=f"memory:{agent_id}"),
                passage_locator=f"memory://{outcome.path}", excerpt=excerpt, retrieved_at=datetime.now(UTC))]
        return result("ok", evidence=evidence, limitations=[outcome.text] if not evidence else [],
                      truncated=truncated)


def memory_tool_port(engine, guard, service: MemoryService | None = None,
                     settings: MemorySettings | None = None) -> MemoryToolPort:
    """Adapter dựng một lần cho worker; guard dùng chung với các port nguồn khác (cùng đường authorize)."""
    return MemoryToolPort(engine, guard, service, settings)
